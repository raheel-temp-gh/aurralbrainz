import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import numpy as np
from scipy.sparse import csr_matrix

from origin_sync import log, push_delta
from search_index import TRACK_MIN_LISTENERS, connect_duckdb, root, tracks_query, work

BATCH = 2048
SCHEMA = """CREATE TABLE related (
    recording BLOB PRIMARY KEY CHECK(length(recording) = 16),
    matches BLOB NOT NULL CHECK(length(matches) BETWEEN 18 AND 540 AND length(matches) % 18 = 0)
) WITHOUT ROWID"""


def top_recordings(con: duckdb.DuckDBPyConnection, source: Path, scratch: Path) -> None:
    con.execute("""
        COPY (
            SELECT user_id, try_cast(mbid AS UUID) AS recording, n, user_id % 64 AS bucket
            FROM read_parquet(?) WHERE user_id IS NOT NULL AND recording IS NOT NULL
        ) TO ? (FORMAT parquet, PARTITION_BY (bucket))
    """, [str(source / "*.parquet"), str(scratch / "counts")])
    con.execute("CREATE TEMP TABLE favorites (user_id BIGINT, recording UUID, weight DOUBLE)")
    for folder in sorted((scratch / "counts").glob("bucket=*")):
        con.execute("""
            INSERT INTO favorites
            SELECT user_id, recording, ln(1 + sum(n)) FROM read_parquet(?)
            GROUP BY user_id, recording HAVING sum(n) >= 3
            QUALIFY row_number() OVER (PARTITION BY user_id ORDER BY sum(n) DESC, recording) <= 300
        """, [str(folder / "*.parquet")])


def score(con: duckdb.DuckDBPyConnection, catalog: str) -> None:
    con.execute(f"""
        CREATE TEMP TABLE eligible AS
        SELECT recording, artist, row_number() OVER (ORDER BY hash(recording), recording)::INT - 1 AS i
        FROM ({catalog}) JOIN (
            SELECT recording FROM favorites GROUP BY recording HAVING count(*) >= 3
        ) USING (recording)
    """)
    rows = con.execute("""
        SELECT i, dense_rank() OVER (ORDER BY user_id)::INT - 1 AS listener, weight
        FROM favorites JOIN eligible USING (recording)
    """).fetchnumpy()
    if not len(rows["i"]):
        raise ValueError("No eligible recordings")
    plays = csr_matrix((rows["weight"], (rows["i"], rows["listener"])))
    norms = np.sqrt(plays.multiply(plays).sum(axis=1)).A1
    listeners = plays.copy()
    listeners.data.fill(1)
    by_listener = plays.T.tocsr()
    heard = listeners.T.tocsr()
    con.execute("CREATE TEMP TABLE pairs (seed INT, neighbor INT, score DOUBLE)")
    for start in range(0, plays.shape[0], BATCH):
        shared = listeners[start:start + BATCH] @ heard
        dots = plays[start:start + BATCH] @ by_listener
        # Both products have the same positive entries, but sparse storage order isn't guaranteed.
        shared.sort_indices()
        dots.sort_indices()
        keep = np.flatnonzero(shared.data >= 3)
        i = start + np.searchsorted(shared.indptr[1:], keep, side="right")
        j = shared.indices[keep]
        n = shared.data[keep]
        batch = {"seed": i, "neighbor": j, "score": dots.data[keep] / (norms[i] * norms[j]) * n / (n + 10)}
        con.execute("INSERT INTO pairs SELECT * FROM batch WHERE seed <> neighbor")


def snapshot(con: duckdb.DuckDBPyConnection, db: sqlite3.Connection) -> int:
    rows = con.execute("""
        WITH ranked AS (
            SELECT p.*, e.recording, row_number() OVER (
                PARTITION BY seed, artist ORDER BY score DESC, neighbor
            ) AS r FROM pairs p JOIN eligible e ON e.i = p.neighbor
        ), chosen AS (
            SELECT * FROM ranked WHERE r <= 2
            QUALIFY row_number() OVER (PARTITION BY seed ORDER BY score DESC, neighbor) <= 30
        )
        SELECT unhex(replace(e.recording::VARCHAR, '-', '')),
               unhex(string_agg(replace(c.recording::VARCHAR, '-', '') || printf('%04x', round(score * 65535)::INT),
                                '' ORDER BY score DESC, neighbor))
        FROM chosen c JOIN eligible e ON e.i = c.seed GROUP BY e.recording ORDER BY e.recording
    """)
    db.execute(SCHEMA)
    count = 0
    while batch := rows.fetchmany(5000):
        db.executemany("INSERT INTO related VALUES (?, ?)", batch)
        count += len(batch)
    if not count:
        raise ValueError("Empty related recording snapshot")
    return count


def export_edges(con: duckdb.DuckDBPyConnection, target: Path) -> None:
    part = target.with_suffix(".parquet.part")
    con.execute("""
        COPY (
            WITH ranked AS (
                SELECT p.seed, p.neighbor, p.score, e.recording,
                       row_number() OVER (PARTITION BY p.seed, e.artist ORDER BY p.score DESC, p.neighbor) AS r
                FROM pairs p JOIN eligible e ON e.i = p.neighbor
            ), chosen AS (
                SELECT seed, neighbor, score, recording AS neighbor_recording FROM ranked WHERE r <= 2
                QUALIFY row_number() OVER (PARTITION BY seed ORDER BY score DESC, neighbor) <= 30
            )
            SELECT s.recording AS seed, c.neighbor_recording AS neighbor, c.score::FLOAT AS score
            FROM chosen c JOIN eligible s ON s.i = c.seed
        ) TO ? (FORMAT parquet, COMPRESSION zstd)
    """, [str(part)])
    part.replace(target)


def build(target: Path, scratch: Path, edges_target: Path | None = None) -> None:
    with connect_duckdb() as con:
        log("related: collecting listener favorites")
        top_recordings(con, root / "lb" / "recording", scratch)
        log("related: scoring shared listeners")
        score(con, f"SELECT recording::UUID AS recording, artist FROM ({tracks_query(TRACK_MIN_LISTENERS)})")
        if edges_target is not None:
            export_edges(con, edges_target)
            ab_moods = edges_target.parent / "ab_moods.parquet"
            if ab_moods.exists():
                from acoustic.diffuse import diffuse_audio
                audio_count = diffuse_audio(ab_moods, edges_target, edges_target.parent / "recording_audio.parquet")
                log(f"related: diffused {audio_count} 10D audio vectors")
        with closing(sqlite3.connect(target)) as db, db:
            count = snapshot(con, db)
        log(f"related: {count} recordings")


if __name__ == "__main__":
    with TemporaryDirectory(dir=work) as tmp:
        folder = Path(tmp)
        edges_path = work / "related_edges.parquet"
        if sys.argv[1] == "seed-sqlite":
            build(Path(sys.argv[2]), folder, edges_path)
        elif sys.argv[1] == "sync":
            path = folder / "related.sqlite"
            build(path, folder, edges_path)
            push_delta("related", path)
            audio = work / "recording_audio.parquet"
            if audio.exists():
                from acoustic.publish_hints import sync
                sync(audio)
        else:
            sys.exit("Expected sync or seed-sqlite <tracks.sqlite>")
