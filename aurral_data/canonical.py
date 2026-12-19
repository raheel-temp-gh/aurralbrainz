import argparse
import os
import re
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

DEFAULT_CANONICAL_URL = "https://data.metabrainz.org/pub/musicbrainz/canonical_data/"
DUMP_DIR_RE = re.compile(r'href="(musicbrainz-canonical-dump-[^"/]+/)"', re.I)
ARCHIVE_RE = re.compile(r'href="(musicbrainz-canonical-dump-[^"]+\.tar(?:\.zst|\.gz)?)"', re.I)
USER_AGENT = "aurral-data"


def ensure_canonical_tables(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS canonical_recording_redirects (
            recording UUID PRIMARY KEY,
            canonical_recording UUID NOT NULL,
            canonical_release UUID
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS canonical_release_redirects (
            release UUID PRIMARY KEY,
            canonical_release UUID NOT NULL,
            release_group UUID
        )
    """)


def _extract_csvs_from_archive(archive_path: Path, dest: Path) -> tuple[Path | None, Path | None]:
    wanted = {
        "canonical_recording_redirect.csv": None,
        "canonical_release_redirect.csv": None,
    }
    if archive_path.name.endswith((".zst", ".zstd")):
        proc = subprocess.Popen(
            ["zstd", "-dc", str(archive_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert proc.stdout is not None
        try:
            with tarfile.open(fileobj=proc.stdout, mode="r|*") as archive:
                for member in archive:
                    base = Path(member.name).name
                    if member.isfile() and base in wanted:
                        target = dest / base
                        src = archive.extractfile(member)
                        if src is not None:
                            with target.open("wb") as output:
                                shutil.copyfileobj(src, output)
                            wanted[base] = target
                    if all(wanted.values()):
                        break
        finally:
            proc.stdout.close()
            proc.wait()
    else:
        with tarfile.open(archive_path, mode="r:*") as archive:
            for member in archive:
                base = Path(member.name).name
                if member.isfile() and base in wanted:
                    target = dest / base
                    src = archive.extractfile(member)
                    if src is not None:
                        with target.open("wb") as output:
                            shutil.copyfileobj(src, output)
                        wanted[base] = target
                if all(wanted.values()):
                    break
    if not all(wanted.values()):
        raise ValueError("Incomplete canonical redirect archive")
    return wanted["canonical_recording_redirect.csv"], wanted["canonical_release_redirect.csv"]


def _resolve_csvs(source: Path, tmp_dir: Path) -> tuple[Path | None, Path | None]:
    if source.is_dir():
        rec = next(source.rglob("canonical_recording_redirect.csv"), None)
        rel = next(source.rglob("canonical_release_redirect.csv"), None)
        return rec, rel
    if source.name == "canonical_recording_redirect.csv":
        sibling = source.parent / "canonical_release_redirect.csv"
        return source, sibling if sibling.exists() else None
    if source.name == "canonical_release_redirect.csv":
        sibling = source.parent / "canonical_recording_redirect.csv"
        return sibling if sibling.exists() else None
    return _extract_csvs_from_archive(source, tmp_dir)


def ingest_canonical(con: duckdb.DuckDBPyConnection, source: Path) -> dict[str, int]:
    ensure_canonical_tables(con)
    counts = {"recordings": 0, "releases": 0}
    with TemporaryDirectory(prefix="aurral-canonical-") as tmp:
        rec_csv, rel_csv = _resolve_csvs(source, Path(tmp))
        if rec_csv is not None and rec_csv.exists():
            con.execute("""
                CREATE OR REPLACE TABLE canonical_recording_redirects AS
                SELECT DISTINCT ON (recording)
                    TRY_CAST(recording_mbid AS UUID) AS recording,
                    TRY_CAST(canonical_recording_mbid AS UUID) AS canonical_recording,
                    TRY_CAST(canonical_release_mbid AS UUID) AS canonical_release
                FROM read_csv(?, header = true, all_varchar = true)
                WHERE TRY_CAST(recording_mbid AS UUID) IS NOT NULL
                  AND TRY_CAST(canonical_recording_mbid AS UUID) IS NOT NULL
                  AND TRY_CAST(recording_mbid AS UUID) <> TRY_CAST(canonical_recording_mbid AS UUID)
                ORDER BY recording, canonical_recording
            """, [str(rec_csv)])
            counts["recordings"] = int(con.execute("SELECT count(*) FROM canonical_recording_redirects").fetchone()[0])
        if rel_csv is not None and rel_csv.exists():
            con.execute("""
                CREATE OR REPLACE TABLE canonical_release_redirects AS
                SELECT DISTINCT ON (release)
                    TRY_CAST(release_mbid AS UUID) AS release,
                    TRY_CAST(canonical_release_mbid AS UUID) AS canonical_release,
                    TRY_CAST(release_group_mbid AS UUID) AS release_group
                FROM read_csv(?, header = true, all_varchar = true)
                WHERE TRY_CAST(release_mbid AS UUID) IS NOT NULL
                  AND TRY_CAST(canonical_release_mbid AS UUID) IS NOT NULL
                ORDER BY release, canonical_release
            """, [str(rel_csv)])
            counts["releases"] = int(con.execute("SELECT count(*) FROM canonical_release_redirects").fetchone()[0])
    return counts


def _fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read().decode("utf-8", errors="replace")


def latest_dump_url(base_url: str = DEFAULT_CANONICAL_URL) -> str:
    root_url = base_url.rstrip("/") + "/"
    dirs = sorted(set(DUMP_DIR_RE.findall(_fetch_text(root_url))))
    if not dirs:
        raise RuntimeError(f"No canonical dump directories found at {root_url}")
    latest_dir = root_url + dirs[-1]
    archives = sorted(set(ARCHIVE_RE.findall(_fetch_text(latest_dir))))
    if not archives:
        raise RuntimeError(f"No canonical dump archive found at {latest_dir}")
    preferred = [a for a in archives if a.endswith(".tar.zst")] or archives
    return latest_dir + preferred[-1]


def download_latest(dest_dir: Path, base_url: str = DEFAULT_CANONICAL_URL) -> Path:
    url = latest_dump_url(base_url)
    target = dest_dir / url.rsplit("/", 1)[-1]
    part = target.with_suffix(target.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=300) as resp, part.open("wb") as out:
        while chunk := resp.read(1024 * 1024):
            out.write(chunk)
    part.replace(target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest MetaBrainz canonical recording and release redirects")
    parser.add_argument("command", choices=("sync",), default="sync", nargs="?")
    parser.add_argument("--source", type=Path, default=None, help="Local canonical dump archive, directory, or CSV")
    parser.add_argument("--url", default=os.environ.get("CANONICAL_DUMP_URL", DEFAULT_CANONICAL_URL))
    args = parser.parse_args()

    from build import connect, log, work

    con = connect()
    try:
        con.begin()
        if args.source is not None:
            counts = ingest_canonical(con, args.source)
        else:
            with TemporaryDirectory(dir=work, prefix="canonical-dl-") as tmp:
                archive = download_latest(Path(tmp), args.url)
                counts = ingest_canonical(con, archive)
        if not any(counts.values()):
            raise ValueError("Empty canonical redirect snapshot")
        con.commit()
        log(f"canonical: loaded {counts['recordings']} recording redirects, {counts['releases']} release redirects")
    finally:
        con.close()


if __name__ == "__main__":
    main()
