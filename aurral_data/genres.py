import csv
import json
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import asyncpg
import duckdb

SQL = Path(__file__).resolve().parent / "sql"
DSN = os.environ.get("MUSICBRAINZ_DSN", "postgresql://musicbrainz:musicbrainz@127.0.0.1:5432/musicbrainz_db")
PRIOR_VOTES = 2.0
SUBGENRE_WEIGHT = 0.75
MIN_DIRECT_FOR_SUBGENRE = 2
SMALL_ARTIST_MAX_VOTES = 3

ACRONYM_TOKENS = {
    "aor": "AOR",
    "asmr": "ASMR",
    "bh": "BH",
    "c86": "C86",
    "diy": "DIY",
    "dnb": "DnB",
    "eai": "EAI",
    "ebm": "EBM",
    "edm": "EDM",
    "fm": "FM",
    "idm": "IDM",
    "midi": "MIDI",
    "mpb": "MPB",
    "nrg": "NRG",
    "nwobhm": "NWOBHM",
    "opm": "OPM",
    "ost": "OST",
    "r&b": "R&B",
    "rkt": "RKT",
    "tbm": "TBM",
    "uk": "UK",
    "uk82": "UK82",
    "ukg": "UKG",
    "us": "US",
}

LOWERCASE_CONNECTORS = {
    "'n'",
    "a",
    "à",
    "and",
    "au",
    "aux",
    "da",
    "das",
    "de",
    "del",
    "des",
    "di",
    "do",
    "dos",
    "du",
    "e",
    "el",
    "en",
    "et",
    "in",
    "la",
    "le",
    "les",
    "of",
    "on",
    "the",
    "to",
    "y",
}


def genre_key(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).lower()
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def _format_part(part: str) -> str:
    low = part.lower()
    if low in ACRONYM_TOKENS:
        return ACRONYM_TOKENS[low]
    if low.startswith("d'") and len(low) > 2:
        return "d'" + _format_part(low[2:])
    if not low:
        return ""
    return low[0].upper() + low[1:]


@lru_cache(maxsize=8192)
def format_genre_name(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(name or ""))).strip()
    if not cleaned:
        return ""
    words = cleaned.split(" ")
    formatted: list[str] = []
    for index, word in enumerate(words):
        low = word.lower()
        if index > 0 and low in LOWERCASE_CONNECTORS:
            formatted.append(low)
            continue
        if low in ACRONYM_TOKENS:
            formatted.append(ACRONYM_TOKENS[low])
            continue
        formatted.append("-".join(_format_part(part) for part in word.split("-")))
    return " ".join(formatted)


def format_genres(values) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for raw in values or ():
        name = format_genre_name(raw)
        key = re.sub(r"[\s_-]+", "", name.lower())
        if not name or not key or key in seen:
            continue
        seen.add(key)
        ordered.append(name)
    return ordered


def _format_csv_columns(src: Path, dst: Path, columns: tuple[int, ...]) -> None:
    with src.open("r", newline="", encoding="utf-8") as fin, dst.open("w", newline="", encoding="utf-8") as fout:
        reader = csv.reader(fin)
        writer = csv.writer(fout)
        for row in reader:
            for idx in columns:
                if idx < len(row):
                    row[idx] = format_genre_name(row[idx])
            writer.writerow(row)


async def export(folder: Path) -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    raw_counts = folder / "artist_genre_counts.raw.csv"
    raw_subgenres = folder / "genre_subgenres.raw.csv"
    counts_path = folder / "artist_genre_counts.csv"
    subgenres_path = folder / "genre_subgenres.csv"
    connection = await asyncpg.connect(DSN, command_timeout=600)
    try:
        await connection.copy_from_query(
            (SQL / "artist_genre_counts.sql").read_text(),
            output=str(raw_counts),
            format="csv",
        )
        await connection.copy_from_query(
            (SQL / "genre_subgenres.sql").read_text(),
            output=str(raw_subgenres),
            format="csv",
        )
    finally:
        await connection.close()
    _format_csv_columns(raw_counts, counts_path, (1,))
    _format_csv_columns(raw_subgenres, subgenres_path, (0, 1))
    raw_counts.unlink(missing_ok=True)
    raw_subgenres.unlink(missing_ok=True)
    return counts_path, subgenres_path


async def export_release_group_genres(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    raw_counts = folder / "release_group_genre_counts.raw.csv"
    counts_path = folder / "release_group_genre_counts.csv"
    connection = await asyncpg.connect(DSN, command_timeout=600)
    try:
        await connection.copy_from_query(
            (SQL / "release_group_genre_counts.sql").read_text(),
            output=str(raw_counts),
            format="csv",
        )
    finally:
        await connection.close()
    _format_csv_columns(raw_counts, counts_path, (1,))
    raw_counts.unlink(missing_ok=True)
    return counts_path


def _load_ranked_genre_table(con: duckdb.DuckDBPyConnection, table: str, path: Path) -> None:
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE {table} AS
        SELECT
            entity,
            list(genre ORDER BY cnt DESC, lower(genre) ASC, genre ASC) AS genres
        FROM (
            SELECT entity, genre, sum(cnt) AS cnt
            FROM read_csv(
                ?,
                auto_detect=false,
                header=false,
                delim=',',
                quote='"',
                escape='"',
                columns={{'entity': 'UUID', 'genre': 'VARCHAR', 'cnt': 'BIGINT'}}
            )
            WHERE cnt > 0 AND length(trim(coalesce(genre, ''))) > 0
            GROUP BY entity, genre
        )
        GROUP BY entity
        """,
        [str(path)],
    )


HEX_BUCKETS = "0123456789abcdef"
SYNC_CHUNK = 2_500


def _apply_artist_genre_chunk(
    con: duckdb.DuckDBPyConnection,
    chunk: list[tuple[str, list[str]]],
) -> None:
    con.execute("CREATE OR REPLACE TEMP TABLE genre_artist_batch (id UUID, genres VARCHAR[])")
    con.executemany("INSERT INTO genre_artist_batch VALUES (?, ?)", chunk)
    rows = con.execute("""
        SELECT c.id::VARCHAR, c.doc, b.genres
        FROM core c
        JOIN genre_artist_batch b ON b.id = c.id
    """).fetchall()
    updates = []
    for mbid, doc_str, next_genres in rows:
        doc = json.loads(doc_str)
        doc["genres"] = list(next_genres)
        updates.append((mbid, list(next_genres), json.dumps(doc, separators=(",", ":"), ensure_ascii=False)))
    con.execute("DROP TABLE IF EXISTS genre_artist_batch")
    if not updates:
        return
    con.execute("CREATE OR REPLACE TEMP TABLE genre_artist_updates (id UUID, genres VARCHAR[], doc VARCHAR)")
    con.executemany("INSERT INTO genre_artist_updates VALUES (?, ?, ?)", updates)
    con.execute("""
        UPDATE core
        SET genres = u.genres, doc = u.doc
        FROM genre_artist_updates u
        WHERE core.id = u.id
    """)
    con.execute("DROP TABLE IF EXISTS genre_artist_updates")


def _apply_album_genre_chunk(
    con: duckdb.DuckDBPyConnection,
    chunk: list[tuple[str, list[str]]],
) -> None:
    con.execute("CREATE OR REPLACE TEMP TABLE genre_album_batch (rg UUID, genres VARCHAR[])")
    con.executemany("INSERT INTO genre_album_batch VALUES (?, ?)", chunk)
    rows = con.execute("""
        SELECT d.rg::VARCHAR, d.doc, b.genres
        FROM album_docs d
        JOIN genre_album_batch b ON b.rg = d.rg
    """).fetchall()
    updates = []
    for rg, doc_str, next_genres in rows:
        doc = json.loads(doc_str)
        doc["genres"] = list(next_genres)
        updates.append((rg, json.dumps(doc, separators=(",", ":"), ensure_ascii=False)))
    con.execute("DROP TABLE IF EXISTS genre_album_batch")
    if not updates:
        return
    con.execute("CREATE OR REPLACE TEMP TABLE genre_album_updates (rg UUID, doc VARCHAR)")
    con.executemany("INSERT INTO genre_album_updates VALUES (?, ?)", updates)
    con.execute("""
        UPDATE album_docs
        SET doc = u.doc, dirty = true
        FROM genre_album_updates u
        WHERE album_docs.rg = u.rg
    """)
    con.execute("DROP TABLE IF EXISTS genre_album_updates")


def sync_entity_genres(
    con: duckdb.DuckDBPyConnection,
    artist_counts_path: Path,
    rg_counts_path: Path,
    dry_run: bool = False,
) -> dict[str, int]:
    artists_changed = 0
    _load_ranked_genre_table(con, "incoming_artist_genres", artist_counts_path)
    try:
        for bucket in HEX_BUCKETS:
            pending: list[tuple[str, list[str]]] = []
            cursor = con.execute(
                """
                SELECT c.id::VARCHAR, coalesce(c.genres, []::VARCHAR[]), coalesce(g.genres, []::VARCHAR[])
                FROM core c
                LEFT JOIN incoming_artist_genres g ON g.entity = c.id
                WHERE left(c.id::VARCHAR, 1) = ?
                  AND coalesce(c.genres, []::VARCHAR[]) IS DISTINCT FROM coalesce(g.genres, []::VARCHAR[])
                """,
                [bucket],
            )
            while rows := cursor.fetchmany(10_000):
                for mbid, current, incoming in rows:
                    next_genres = format_genres(incoming)
                    if next_genres != list(current or ()):
                        pending.append((mbid, next_genres))
            artists_changed += len(pending)
            if not dry_run:
                for start in range(0, len(pending), SYNC_CHUNK):
                    _apply_artist_genre_chunk(con, pending[start : start + SYNC_CHUNK])
    finally:
        con.execute("DROP TABLE IF EXISTS incoming_artist_genres")

    albums_changed = 0
    _load_ranked_genre_table(con, "incoming_rg_genres", rg_counts_path)
    try:
        for bucket in HEX_BUCKETS:
            pending = []
            cursor = con.execute(
                """
                SELECT
                    d.rg::VARCHAR,
                    CASE
                        WHEN json_type(json_extract(d.doc, '$.genres')) = 'ARRAY'
                        THEN json_extract(d.doc, '$.genres')::VARCHAR[]
                        ELSE []::VARCHAR[]
                    END,
                    coalesce(g.genres, []::VARCHAR[])
                FROM album_docs d
                LEFT JOIN incoming_rg_genres g ON g.entity = d.rg
                WHERE left(d.rg::VARCHAR, 1) = ?
                  AND (
                      CASE
                          WHEN json_type(json_extract(d.doc, '$.genres')) = 'ARRAY'
                          THEN json_extract(d.doc, '$.genres')::VARCHAR[]
                          ELSE []::VARCHAR[]
                      END
                  ) IS DISTINCT FROM coalesce(g.genres, []::VARCHAR[])
                """,
                [bucket],
            )
            while rows := cursor.fetchmany(10_000):
                for rg, current, incoming in rows:
                    next_genres = format_genres(incoming)
                    if next_genres != list(current or ()):
                        pending.append((rg, next_genres))
            albums_changed += len(pending)
            if not dry_run:
                for start in range(0, len(pending), SYNC_CHUNK):
                    _apply_album_genre_chunk(con, pending[start : start + SYNC_CHUNK])
    finally:
        con.execute("DROP TABLE IF EXISTS incoming_rg_genres")

    return {"artists": artists_changed, "albums": albums_changed}


def genre_artists(
    con: duckdb.DuckDBPyConnection,
    counts_path: Path,
    subgenres_path: Path,
    limit: int,
) -> list[tuple[str, str]]:
    return con.execute(
        f"""
        WITH counts AS (
            SELECT artist, genre, count::DOUBLE AS cnt
            FROM read_csv(
                ?,
                auto_detect=false,
                header=false,
                delim=',',
                quote='"',
                escape='"',
                columns={{'artist': 'UUID', 'genre': 'VARCHAR', 'count': 'BIGINT'}}
            )
            WHERE count > 0
        ),
        subgenres AS (
            SELECT parent, child
            FROM read_csv(
                ?,
                auto_detect=false,
                header=false,
                delim=',',
                quote='"',
                escape='"',
                columns={{'parent': 'VARCHAR', 'child': 'VARCHAR'}}
            )
        ),
        artist_max AS (
            SELECT artist, max(cnt) AS max_cnt
            FROM counts
            GROUP BY artist
        ),
        child_boost AS (
            SELECT c.artist, s.parent AS genre, max(c.cnt) AS child_cnt
            FROM counts c
            JOIN subgenres s ON s.child = c.genre
            GROUP BY c.artist, s.parent
        ),
        artists AS (
            SELECT DISTINCT ON (id) id, name, image FROM core
        ),
        listeners AS (
            SELECT artist, max(listeners) AS listeners FROM artist_stats GROUP BY artist
        ),
        scored AS (
            SELECT
                t.genre,
                a.id,
                a.name,
                a.image,
                coalesce(l.listeners, 0) AS listeners,
                CASE
                    WHEN t.cnt >= {MIN_DIRECT_FOR_SUBGENRE} OR m.max_cnt <= {SMALL_ARTIST_MAX_VOTES}
                        THEN greatest(t.cnt, {SUBGENRE_WEIGHT} * coalesce(b.child_cnt, 0.0))
                    ELSE t.cnt
                END / (m.max_cnt + {PRIOR_VOTES}) AS affinity
            FROM counts t
            JOIN artists a ON a.id = t.artist
            JOIN artist_max m ON m.artist = t.artist
            LEFT JOIN child_boost b ON b.artist = t.artist AND b.genre = t.genre
            LEFT JOIN listeners l ON l.artist = a.id
        )
        SELECT
            genre,
            to_json(list(struct_pack(id := id, name := name, image := image, listeners := shown(listeners)) ORDER BY rank))
        FROM (
            SELECT
                genre, id, name, image, listeners,
                row_number() OVER (
                    PARTITION BY genre
                    ORDER BY pow(affinity, 2.0) * listeners DESC, affinity DESC, listeners DESC, id
                ) AS rank
            FROM scored
        )
        WHERE rank <= ?
        GROUP BY genre
        """,
        [str(counts_path), str(subgenres_path), limit],
    ).fetchall()
