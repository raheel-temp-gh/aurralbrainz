import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import duckdb

from acoustic import AUDIO_DIMS
from origin_sync import log, push_delta

SCHEMA = """CREATE TABLE audio_hints (
    recording BLOB PRIMARY KEY CHECK(length(recording) = 16),
    features BLOB NOT NULL CHECK(length(features) = 11)
) WITHOUT ROWID"""


def _quantize(value: float) -> int:
    clamped = max(0.0, min(1.0, float(value)))
    return round(clamped * 255)


def pack_features(values: tuple[float, ...], confidence: float = 1.0) -> bytes:
    return bytes([*(_quantize(v) for v in values), _quantize(confidence)])


def build_snapshot(source: Path, db: sqlite3.Connection) -> int:
    if not source.exists():
        raise FileNotFoundError(f"Missing acoustic parquet: {source}")
    cols = ", ".join(AUDIO_DIMS)
    con = duckdb.connect(":memory:")
    con.execute(f"SET memory_limit='{os.environ.get('DUCKDB_MEMORY', '5GB')}'")
    con.execute(f"SET threads={os.environ.get('DUCKDB_THREADS', '4')}")
    try:
        schema_cols = {row[0] for row in con.execute(f"DESCRIBE SELECT * FROM read_parquet(?)", [str(source)]).fetchall()}
        conf_expr = "coalesce(confidence, 1.0)::DOUBLE" if "confidence" in schema_cols else "1.0::DOUBLE"
        cursor = con.execute(
            f"SELECT recording::VARCHAR, {cols}, {conf_expr} FROM read_parquet(?) ORDER BY recording",
            [str(source)],
        )
        db.execute(SCHEMA)
        count = 0
        while batch := cursor.fetchmany(10_000):
            rows = []
            for row in batch:
                try:
                    rec_bytes = UUID(str(row[0])).bytes
                except ValueError:
                    continue
                rows.append((rec_bytes, pack_features(row[1:11], row[11])))
            if rows:
                db.executemany("INSERT OR REPLACE INTO audio_hints VALUES (?, ?)", rows)
                count += len(rows)
        if not count:
            raise ValueError("Empty audio hints snapshot")
        return count
    finally:
        con.close()


def sync(source: Path, work_dir: Path | None = None) -> int:
    base_tmp = work_dir or source.parent
    base_tmp.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=base_tmp, prefix="audio-hints-") as tmp:
        delta = Path(tmp) / "audio-hints.sqlite"
        with closing(sqlite3.connect(delta)) as db:
            count = build_snapshot(source, db)
            db.commit()
        push_delta("audio", delta)
        log(f"audio: pushed {count} recording hints to origin")
        return count


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish diffused AcousticBrainz audio hints to origin")
    parser.add_argument("source", type=Path, help="Path to recording_audio.parquet or ab_moods.parquet")
    args = parser.parse_args()
    sync(args.source)


if __name__ == "__main__":
    main()
