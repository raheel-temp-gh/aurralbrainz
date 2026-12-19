import asyncio
import os
import sqlite3
import sys
from pathlib import Path

import asyncpg
import duckdb

from build import check_limit, log, work
from origin_sync import push_delta, write_ids_delta
from songs import PICK

SQL = Path(__file__).resolve().parent / "sql"
DSN = os.environ.get("MUSICBRAINZ_DSN", "postgresql://musicbrainz:musicbrainz@127.0.0.1:5432/musicbrainz_db")
SOURCES = ("isrcs", "recording_urls", "album_urls", "artist_urls")
SEND_LIMIT = int(os.environ.get("IDS_LIMIT", "200000"))
CHUNK_ROWS = 100_000
SCHEMA = "CREATE TABLE IF NOT EXISTS ids (key TEXT PRIMARY KEY, recording BLOB, album BLOB, artist BLOB NOT NULL) WITHOUT ROWID;"
COLUMNS = "key VARCHAR, recording UUID, album UUID, artist UUID"


async def export(folder: Path) -> None:
    connection = await asyncpg.connect(DSN, command_timeout=1800)
    for source in SOURCES:
        await connection.copy_from_query((SQL / f"id_{source}.sql").read_text(), output=str(folder / f"{source}.csv"), format="csv")
    await connection.close()


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(str(work / "ids.duckdb"))
    con.execute(f"SET memory_limit='{os.environ.get('DUCKDB_MEMORY', '5GB')}'")
    con.execute(f"SET threads={os.environ.get('DUCKDB_THREADS', '4')}")
    con.execute(f"SET temp_directory='{work / 'tmp'}'")
    con.execute(f"ATTACH '{work / 'build.duckdb'}' AS build (READ_ONLY)")
    con.execute(f"CREATE TABLE IF NOT EXISTS sent ({COLUMNS})")
    return con


def collect(con: duckdb.DuckDBPyConnection, folder: Path) -> None:
    for source in SOURCES:
        con.execute(f"CREATE OR REPLACE TEMP VIEW {source} AS SELECT * FROM read_csv('{folder / source}.csv', columns={{'key': 'VARCHAR', 'gid': 'UUID'}})")
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE fresh AS
        WITH albums AS (
            SELECT DISTINCT ON (rg) rg, type, secondaryTypes, artistId FROM build.summaries WHERE NOT bootlegOnly
        ),
        recording_keys AS (
            SELECT key, gid FROM isrcs
            UNION ALL
            SELECT key, gid FROM recording_urls
        ),
        homes AS (
            SELECT r.recording, arg_max(r.rg, {PICK}) AS album, arg_max(r.artist, {PICK}) AS artist
            FROM build.recordings r JOIN albums s ON s.rg = r.rg
            WHERE r.artist IS NOT NULL AND r.recording IN (SELECT gid FROM recording_keys)
            GROUP BY r.recording
        ),
        plays AS (
            SELECT recording, max(listeners) AS listeners FROM build.recording_stats GROUP BY recording
        )
        SELECT * FROM (
            SELECT rk.key, rk.gid AS recording, homes.album, homes.artist
            FROM recording_keys rk JOIN homes ON homes.recording = rk.gid LEFT JOIN plays ON plays.recording = rk.gid
            QUALIFY row_number() OVER (PARTITION BY rk.key ORDER BY coalesce(plays.listeners, 0) DESC, rk.gid) = 1
        )
        UNION ALL
        SELECT album_urls.key, NULL, min(albums.rg), min_by(albums.artistId, albums.rg)
        FROM album_urls JOIN albums ON albums.rg = album_urls.gid
        WHERE albums.artistId IS NOT NULL
        GROUP BY album_urls.key
        UNION ALL
        SELECT artist_urls.key, NULL, NULL, min(artist_urls.gid)
        FROM artist_urls
        WHERE artist_urls.gid IN (SELECT id FROM build.core)
        GROUP BY artist_urls.key
    """)
    con.execute("""
        CREATE OR REPLACE TEMP TABLE changed AS
        SELECT row_number() OVER () AS n, * FROM (SELECT * FROM fresh EXCEPT SELECT * FROM sent)
    """)
    con.execute("CREATE OR REPLACE TEMP TABLE removed AS SELECT row_number() OVER () AS n, key FROM sent ANTI JOIN fresh USING (key)")


def send(bulk: bool, dry_run: bool) -> None:
    with connect() as con:
        if not bulk and not con.execute("SELECT count(*) FROM sent").fetchone()[0]:
            raise RuntimeError("IDs not seeded yet. Run ids.py seed-sqlite with the origin tracks database.")
        folder = work / "ids"
        folder.mkdir(exist_ok=True)
        asyncio.run(export(folder))
        collect(con, folder)
        total = con.execute("SELECT count(*) FROM fresh").fetchone()[0]
        changed = con.execute("SELECT count(*) FROM changed").fetchone()[0]
        removed = con.execute("SELECT count(*) FROM removed").fetchone()[0]
        log(f"ids: {total} keys, {changed} changed, {removed} removed")
        if dry_run:
            return
        check_limit("ids", changed + removed, SEND_LIMIT, bulk)
        delta_path = work / "tmp" / f"delta-ids-{os.getpid()}.sqlite"
        delta_path.parent.mkdir(parents=True, exist_ok=True)
        for start in range(0, changed, CHUNK_ROWS):
            window = f"n > {start} AND n <= {start + CHUNK_ROWS}"
            rows = con.execute(f"SELECT key, recording, album, artist FROM changed WHERE {window} ORDER BY n").fetchall()
            try:
                write_ids_delta(delta_path, rows, [])
                push_delta("ids", delta_path)
            finally:
                if delta_path.exists():
                    delta_path.unlink()
            con.execute(f"DELETE FROM sent WHERE key IN (SELECT key FROM changed WHERE {window})")
            con.execute(f"INSERT INTO sent SELECT key, recording, album, artist FROM changed WHERE {window}")
            log(f"ids: {min(start + CHUNK_ROWS, changed)} of {changed} pushed to origin")
        for start in range(0, removed, CHUNK_ROWS):
            window = f"n > {start} AND n <= {start + CHUNK_ROWS}"
            keys = [key for (key,) in con.execute(f"SELECT key FROM removed WHERE {window}").fetchall()]
            try:
                write_ids_delta(delta_path, [], keys)
                push_delta("ids", delta_path)
            finally:
                if delta_path.exists():
                    delta_path.unlink()
            con.execute(f"DELETE FROM sent WHERE key IN (SELECT key FROM removed WHERE {window})")
        log("ids: done")


def seed_sqlite(tracks_sqlite_path: Path) -> None:
    con = connect()
    folder = work / "ids"
    folder.mkdir(exist_ok=True)
    asyncio.run(export(folder))
    collect(con, folder)
    total = con.execute("SELECT count(*) FROM fresh").fetchone()[0]
    log(f"ids: seeding {total} keys into {tracks_sqlite_path}")
    db = sqlite3.connect(str(tracks_sqlite_path))
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    db.execute("PRAGMA temp_store=MEMORY")
    db.execute("DROP TABLE IF EXISTS ids")
    db.execute(SCHEMA)
    cursor = con.execute("SELECT key, recording, album, artist FROM fresh ORDER BY key")
    written = 0
    while rows := cursor.fetchmany(50_000):
        db.executemany(
            "INSERT INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)",
            [
                (
                    key,
                    recording.bytes if recording is not None else None,
                    album.bytes if album is not None else None,
                    artist.bytes,
                )
                for key, recording, album, artist in rows
            ],
        )
        db.commit()
        written += len(rows)
        if written % 500_000 == 0:
            log(f"ids: {written}/{total} written")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    db.commit()
    db.close()
    con.execute("DELETE FROM sent")
    con.execute("INSERT INTO sent SELECT key, recording, album, artist FROM fresh")
    con.close()
    log(f"ids: seeded {written} keys into {tracks_sqlite_path}")


if __name__ == "__main__":
    if sys.argv[1] == "seed-sqlite":
        seed_sqlite(Path(sys.argv[2]))
    elif sys.argv[1] == "sync":
        send(os.environ.get("ALLOW_BULK") == "1", os.environ.get("DRY_RUN") == "1")
    else:
        raise SystemExit("Expected sync or seed-sqlite")
