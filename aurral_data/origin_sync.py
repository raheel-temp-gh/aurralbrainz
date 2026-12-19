import gzip
import json
import os
import sqlite3
import subprocess
import time
import zlib
from collections.abc import Iterable
from pathlib import Path

CODEC_PLAIN = 0
CODEC_GZIP = 1
CODEC_DEFLATE_DICT = 2

ZDICT_MAX_BYTES = 32768
PUSH_TRIES = 5
REPO_ROOT = Path(__file__).resolve().parent.parent

DOCS_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value BLOB NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS docs (
    key TEXT PRIMARY KEY,
    body BLOB NOT NULL,
    codec INTEGER NOT NULL,
    etag TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS aliases (
    alias TEXT PRIMARY KEY,
    target TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS genres (
    key TEXT PRIMARY KEY,
    genres TEXT NOT NULL
) WITHOUT ROWID;
"""

SEED_DICT_HEADER = (
    b'{"id":"","name":"","sortName":"","type":"Group","disambiguation":"","genres":[],'
    b'"aliases":[],"overview":"","images":[{"kind":"Poster","url":"https://"},'
    b'{"kind":"Cover","url":"https://coverartarchive.org/release/"}],"cover":"https://",'
    b'"links":{},"listeners":0,"albums":[{"id":"","title":"","type":"Album","secondaryTypes":[],'
    b'"releaseStatuses":["Official"],"firstReleaseDate":"2020-01-01","rating":null,"cover":null,'
    b'"trackCount":10,"listeners":0}],"appearsOn":[],"topTracks":[{"recordingId":"","title":"",'
    b'"albumId":"","durationMs":200000,"listeners":0}],"similar":[],"releases":[{"id":"","title":"",'
    b'"status":"Official","country":["US"],"label":[],"media":[{"format":"Digital Media","name":"",'
    b'"position":1}],"trackCount":10,"tracks":[{"id":"","recordingId":"","oldRecordingIds":[],'
    b'"title":"","trackNumber":1,"trackPosition":1,"mediumNumber":1,"durationMs":200000,'
    b'"artistId":"","credits":[{"id":"","name":"","joinPhrase":", "}],"popular":true}],'
    b'"releaseDate":"2020-01-01","disambiguation":""}],"rating":{"value":null,"votes":0}}'
)


def log(message: str) -> None:
    print(time.strftime("%H:%M:%S"), message, flush=True)


def origin_enabled() -> bool:
    return bool(os.environ.get("ORIGIN_SSH") or os.environ.get("ORIGIN_LOCAL_DIR"))


def build_zdict(duckdb_path: Path | None = None) -> bytes:
    chunks = [SEED_DICT_HEADER]
    if duckdb_path and duckdb_path.exists():
        import duckdb

        con = duckdb.connect(str(duckdb_path), read_only=True)
        try:
            con.execute("SET enable_progress_bar=false")
            for (doc,) in con.execute("SELECT doc FROM core LIMIT 30").fetchall():
                if doc:
                    chunks.append(doc.encode("utf-8"))
            for (doc,) in con.execute("SELECT doc FROM album_docs LIMIT 8").fetchall():
                if doc:
                    chunks.append(doc.encode("utf-8"))
        finally:
            con.close()
    raw = b"".join(chunks)
    return raw[-ZDICT_MAX_BYTES:]


def load_zdict(work_dir: Path, duckdb_path: Path | None = None) -> bytes:
    path = Path(os.environ.get("ORIGIN_ZDICT", work_dir / "zdict.bin"))
    if path.exists():
        return path.read_bytes()
    zdict = build_zdict(duckdb_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(zdict)
    log(f"origin: wrote {len(zdict)} byte zdict to {path}")
    return zdict


def compress_doc(raw: bytes, zdict: bytes | None) -> tuple[bytes, int]:
    if len(raw) < 128:
        return raw, CODEC_PLAIN
    if zdict:
        comp = zlib.compressobj(6, zlib.DEFLATED, -15, 8, zlib.Z_DEFAULT_STRATEGY, zdict)
        body = comp.compress(raw) + comp.flush()
        if len(body) < len(raw):
            return body, CODEC_DEFLATE_DICT
        return raw, CODEC_PLAIN
    body = gzip.compress(raw, 6)
    if len(body) < len(raw):
        return body, CODEC_GZIP
    return raw, CODEC_PLAIN


def open_seed_docs_db(path: Path, zdict: bytes) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path))
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    db.execute("PRAGMA temp_store=MEMORY")
    db.execute("PRAGMA cache_size=-131072")
    db.executescript(DOCS_SCHEMA)
    db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('zdict', ?)", (zdict,))
    db.commit()
    return db


def write_docs_delta(
    path: Path,
    docs: list[tuple[str, bytes, int, str]],
    aliases: list[tuple[str, str]],
    meta: list[tuple[str, bytes]] = (),
    genres: list[tuple[str, str]] = (),
) -> None:
    if path.exists():
        path.unlink()
    db = sqlite3.connect(str(path))
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    db.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value BLOB NOT NULL);
        CREATE TABLE docs (key TEXT PRIMARY KEY, body BLOB NOT NULL, codec INTEGER NOT NULL, etag TEXT NOT NULL);
        CREATE TABLE aliases (alias TEXT PRIMARY KEY, target TEXT NOT NULL);
        CREATE TABLE genres (key TEXT PRIMARY KEY, genres TEXT NOT NULL);
        """
    )
    if meta:
        db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", meta)
    if docs:
        db.executemany("INSERT OR REPLACE INTO docs VALUES (?, ?, ?, ?)", docs)
    if aliases:
        db.executemany("INSERT OR REPLACE INTO aliases VALUES (?, ?)", aliases)
    if genres:
        db.executemany("INSERT OR REPLACE INTO genres VALUES (?, ?)", genres)
    db.commit()
    db.close()


def write_search_delta(
    path: Path,
    cols: tuple[str, ...],
    upserts: list[tuple],
    deletes: list[str],
) -> None:
    if path.exists():
        path.unlink()
    db = sqlite3.connect(str(path))
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    col_defs = ", ".join(cols)
    placeholders = ", ".join("?" for _ in cols)
    db.execute(f"CREATE TABLE upserts ({col_defs})")
    db.execute("CREATE TABLE deletes (id TEXT)")
    if upserts:
        db.executemany(f"INSERT INTO upserts VALUES ({placeholders})", upserts)
    if deletes:
        db.executemany("INSERT INTO deletes VALUES (?)", [(eid,) for eid in deletes])
    db.commit()
    db.close()


def write_labels_delta(
    path: Path,
    cols: tuple[str, ...],
    upserts: list[tuple],
    deletes: list[str],
    releases: Iterable[tuple],
    redirects: list[tuple[str, str]],
) -> None:
    if path.exists():
        path.unlink()
    db = sqlite3.connect(str(path))
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    col_defs = ", ".join(cols)
    placeholders = ", ".join("?" for _ in cols)
    db.execute(f"CREATE TABLE upserts ({col_defs})")
    db.execute("CREATE TABLE deletes (id TEXT)")
    db.execute(
        """
        CREATE TABLE label_releases (
            label_id TEXT NOT NULL,
            album_id TEXT NOT NULL,
            catalog_number TEXT,
            title TEXT NOT NULL,
            artist_id TEXT,
            artist_name TEXT NOT NULL DEFAULT '',
            type TEXT NOT NULL DEFAULT 'Album',
            secondary_types TEXT NOT NULL DEFAULT '[]',
            release_date TEXT,
            cover TEXT,
            listeners INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    db.execute("CREATE TABLE label_redirects (old_id TEXT NOT NULL, label_id TEXT NOT NULL)")
    if upserts:
        db.executemany(f"INSERT INTO upserts VALUES ({placeholders})", upserts)
    if deletes:
        db.executemany("INSERT INTO deletes VALUES (?)", [(eid,) for eid in deletes])
    if releases:
        db.executemany("INSERT INTO label_releases VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", releases)
        db.execute("CREATE INDEX idx_delta_lr_pair ON label_releases(label_id, album_id)")
    if redirects:
        db.executemany("INSERT INTO label_redirects VALUES (?, ?)", redirects)
    db.commit()
    db.close()


def write_ids_delta(path: Path, upserts: list[tuple], deletes: list[str]) -> None:
    if path.exists():
        path.unlink()
    db = sqlite3.connect(str(path))
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    db.execute("CREATE TABLE upserts (key TEXT, recording BLOB, album BLOB, artist BLOB)")
    db.execute("CREATE TABLE deletes (key TEXT)")
    if upserts:
        db.executemany(
            "INSERT INTO upserts VALUES (?, ?, ?, ?)",
            [
                (
                    key,
                    recording.bytes if recording is not None else None,
                    album.bytes if album is not None else None,
                    artist.bytes,
                )
                for key, recording, album, artist in upserts
            ],
        )
    if deletes:
        db.executemany("INSERT INTO deletes VALUES (?)", [(k,) for k in deletes])
    db.commit()
    db.close()


def _gzip_file(src: Path, dst: Path) -> None:
    with src.open("rb") as fin, gzip.open(dst, "wb", compresslevel=6) as fout:
        while chunk := fin.read(1024 * 1024):
            fout.write(chunk)


def push_delta(mode: str, delta_path: Path) -> dict:
    local_dir = os.environ.get("ORIGIN_LOCAL_DIR")
    if local_dir:
        apply_ts = REPO_ROOT / "origin" / "apply.ts"
        env = {**os.environ, "DATA_DIR": local_dir}
        res = subprocess.run(
            ["node", str(apply_ts), mode, str(delta_path)],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return json.loads(res.stdout.strip().splitlines()[-1])

    target = os.environ["ORIGIN_SSH"]
    container = os.environ.get("ORIGIN_CONTAINER", "aurral-data")
    ssh_key = os.environ.get("ORIGIN_SSH_KEY")

    gz_path = delta_path.with_suffix(delta_path.suffix + ".gz")
    _gzip_file(delta_path, gz_path)
    cmd = [
        "ssh",
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ConnectTimeout=15",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=6",
    ]
    if ssh_key:
        cmd.extend(["-i", ssh_key])
    cmd.extend([target, f"docker exec -i {container} node /app/apply.ts {mode} --gzip"])

    try:
        for attempt in range(PUSH_TRIES):
            with gz_path.open("rb") as fin:
                proc = subprocess.run(cmd, stdin=fin, capture_output=True, text=True)
            if proc.returncode == 0:
                lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
                return json.loads(lines[-1]) if lines else {"mode": mode}
            err = (proc.stderr or proc.stdout).strip()[:400]
            if attempt == PUSH_TRIES - 1:
                raise RuntimeError(f"origin push {mode} failed (exit {proc.returncode}): {err}")
            wait = min(60, 5 * (2**attempt))
            log(f"origin: push {mode} failed, retrying in {wait}s: {err}")
            time.sleep(wait)
    finally:
        if gz_path.exists():
            gz_path.unlink()
    raise RuntimeError(f"origin push {mode} failed")
