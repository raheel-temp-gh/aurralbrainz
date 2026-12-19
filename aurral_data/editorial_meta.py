import os
from dataclasses import dataclass
from pathlib import Path

import asyncpg
import duckdb

SQL = Path(__file__).resolve().parent / "sql"
DSN = os.environ.get("MUSICBRAINZ_DSN", "postgresql://musicbrainz:musicbrainz@127.0.0.1:5432/musicbrainz_db")

EXPORTS = (
    ("artist_meta", "editorial_artist_meta.sql"),
    ("area_containment", "editorial_area_containment.sql"),
    ("entity_tags", "editorial_entity_tags.sql"),
    ("credits", "editorial_credits.sql"),
    ("recording_links", "editorial_recording_links.sql"),
)


@dataclass(frozen=True)
class EditorialMetaPaths:
    artist_meta: Path | None = None
    area_containment: Path | None = None
    entity_tags: Path | None = None
    credits: Path | None = None
    recording_links: Path | None = None
    genre_counts: Path | None = None


async def export_editorial_meta(folder: Path) -> EditorialMetaPaths:
    folder.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    connection = await asyncpg.connect(DSN, command_timeout=900)
    try:
        for key, sql_file in EXPORTS:
            target = folder / f"{key}.csv"
            await connection.copy_from_query(
                (SQL / sql_file).read_text(),
                output=str(target),
                format="csv",
            )
            paths[key] = target
    finally:
        await connection.close()
    return EditorialMetaPaths(**paths)


def _read_csv_or_empty(con: duckdb.DuckDBPyConnection, table: str, path: Path | None, columns: dict[str, str]) -> None:
    col_defs = ", ".join(f'"{name}" {kind}' for name, kind in columns.items())
    if path is None or not path.exists() or path.stat().st_size == 0:
        con.execute(f"CREATE OR REPLACE TEMP TABLE {table} ({col_defs})")
        return
    col_spec = "{" + ", ".join(f"'{name}': '{kind}'" for name, kind in columns.items()) + "}"
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE {table} AS
        SELECT * FROM read_csv(
            ?,
            auto_detect=false,
            header=false,
            delim=',',
            quote='"',
            escape='"',
            nullstr='',
            columns={col_spec}
        )
        """,
        [str(path)],
    )


def load_editorial_meta(con: duckdb.DuckDBPyConnection, paths: EditorialMetaPaths) -> None:
    _read_csv_or_empty(con, "ed_artist_meta", paths.artist_meta, {
        "artist": "UUID",
        "gender": "VARCHAR",
        "artist_type": "VARCHAR",
        "begin_year": "INTEGER",
        "area_id": "UUID",
        "area_name": "VARCHAR",
        "area_type": "VARCHAR",
        "begin_area_id": "UUID",
        "begin_area_name": "VARCHAR",
        "begin_area_type": "VARCHAR",
    })
    _read_csv_or_empty(con, "ed_area_containment", paths.area_containment, {
        "descendant": "UUID",
        "parent": "UUID",
        "parent_name": "VARCHAR",
        "parent_type": "VARCHAR",
        "depth": "INTEGER",
    })
    _read_csv_or_empty(con, "ed_entity_tags", paths.entity_tags, {
        "kind": "VARCHAR",
        "entity": "UUID",
        "tag": "VARCHAR",
        "count": "BIGINT",
    })
    _read_csv_or_empty(con, "ed_credits", paths.credits, {
        "role": "VARCHAR",
        "artist_id": "VARCHAR",
        "credit_name": "VARCHAR",
        "recording": "UUID",
    })
    _read_csv_or_empty(con, "ed_recording_links", paths.recording_links, {
        "kind": "VARCHAR",
        "recording": "UUID",
        "score": "BIGINT",
    })
    _read_csv_or_empty(con, "ed_genre_counts", paths.genre_counts, {
        "artist": "UUID",
        "genre": "VARCHAR",
        "count": "BIGINT",
    })
