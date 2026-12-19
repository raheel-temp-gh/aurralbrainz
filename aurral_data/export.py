import asyncio
import datetime
import json
import os
import sys
import tempfile
from pathlib import Path

import asyncpg

SQL = Path(__file__).resolve().parent / "sql"
BATCH = int(os.environ.get("BATCH", "100"))
CAA_TYPES = {"Front": "Cover", "Medium": "Disc"}
DSN = os.environ.get("MUSICBRAINZ_DSN", "postgresql://musicbrainz:musicbrainz@127.0.0.1:5432/musicbrainz_db")


def query(name: str) -> str:
    return (SQL / f"{name}.sql").read_text()


def link_type(url: str) -> str:
    domain = url.split("/")[2]
    parts = domain.split(".")
    if len(parts) < 2:
        return domain
    return parts[-2] if parts[-2] != "co" else parts[-3]


def with_links(entity: dict) -> dict:
    entity["links"] = [{"target": url, "type": link_type(url)} for url in entity["links"]]
    return entity


def caa_images(raw: list[dict] | None) -> list[dict]:
    art: dict[str, str] = {}
    for image in raw or []:
        kind = CAA_TYPES.get(image["type"])
        if kind and kind not in art:
            art[kind] = f"https://coverartarchive.org/release/{image['release_gid']}/{image['image_id']}-1200.jpg"
    return [{"CoverType": kind, "Url": url} for kind, url in art.items()]


def emit(kind: str, entity: dict) -> None:
    sys.stdout.write(json.dumps({"t": kind, "id": entity["id"], "v": entity},
                                separators=(",", ":"), ensure_ascii=False, default=str))
    sys.stdout.write("\n")


async def artists_by_id(db: asyncpg.Pool, ids: list[str]) -> list[dict]:
    rows = await db.fetch(query("artist_by_id"), ids)
    return [with_links(json.loads(row["artist"])) for row in rows]


async def export_artists(db: asyncpg.Pool, ids: list[str]) -> None:
    for start in range(0, len(ids), BATCH):
        batch = ids[start:start + BATCH]
        albums: dict[str, list[dict]] = {}
        for row in await db.fetch(query("artist_release_groups"), batch):
            albums.setdefault(str(row["artist"]), []).append({"Id": str(row["gid"])})
        relations: dict[str, list[dict]] = {}
        for row in await db.fetch(query("artist_relations"), batch):
            entry = {
                "id": str(row["related_id"]),
                "name": row["related_name"],
                "relation": row["relation"],
                "attributes": list(row["attributes"] or ()),
                "beginYear": row["begin_year"],
                "endYear": row["end_year"],
                "ended": bool(row["ended"]),
            }
            relations.setdefault(str(row["artist"]), []).append(entry)
        for artist in await artists_by_id(db, batch):
            artist["Albums"] = albums.get(artist["id"], [])
            if artist["id"] in relations:
                artist["Relations"] = relations[artist["id"]]
            emit("artist", artist)


async def export_albums(db: asyncpg.Pool, ids: list[str]) -> None:
    for start in range(0, len(ids), BATCH):
        batch = ids[start:start + BATCH]
        albums = [with_links(json.loads(row["album"])) for row in await db.fetch(query("release_group_by_id"), batch)]
        credits = {str(row["track"]): json.loads(row["credits"]) for row in await db.fetch(query("track_credits"), batch)}
        liner_credits: dict[str, dict[str, list[dict]]] = {}
        liner_relations: dict[str, dict[str, dict]] = {}
        for row in await db.fetch(query("recording_liner_notes"), batch):
            rg = str(row["rg"])
            rec = str(row["recording"])
            kind = row["entry_kind"]
            if kind == "credit":
                liner_credits.setdefault(rg, {}).setdefault(rec, []).append({
                    "role": row["role"],
                    "artistId": str(row["target_id"]),
                    "artistName": row["target_name"],
                    "attributes": list(row["attributes"] or ()),
                })
            elif kind in ("samples", "sampledBy", "remixOf"):
                liner_relations.setdefault(rg, {}).setdefault(rec, {}).setdefault(kind, []).append({
                    "recordingId": str(row["target_id"]),
                    "title": row["target_name"],
                    "artistId": str(row["extra_id"]) if row["extra_id"] else None,
                    "artistName": row["extra_name"] or "",
                })
            elif kind == "cover":
                liner_relations.setdefault(rg, {}).setdefault(rec, {})["isCover"] = True
        credited = sorted({gid for album in albums for gid in album["artistids"]})
        artists = {artist["id"]: artist for offset in range(0, len(credited), BATCH)
                   for artist in await artists_by_id(db, credited[offset:offset + BATCH])}
        for album in albums:
            album["artists"] = [artists[gid] for gid in album.pop("artistids") if gid in artists]
            album["images"] = caa_images(album["images"])
            for release in album["releases"]:
                for track in release["tracks"]:
                    track["credits"] = credits.get(track["id"], [])
            if album["id"] in liner_credits:
                album["recordingCredits"] = liner_credits[album["id"]]
            if album["id"] in liner_relations:
                album["recordingRelations"] = liner_relations[album["id"]]
            emit("album", album)


async def export_labels(db: asyncpg.Pool, ids: list[str]) -> None:
    for start in range(0, len(ids), BATCH):
        batch = ids[start:start + BATCH]
        rows = await db.fetch(query("label_by_id"), batch)
        for row in rows:
            label = with_links(json.loads(row["label"]))
            emit("label", label)


async def ids_for(db: asyncpg.Pool, kind: str, mode: str, since: str | None) -> list[str]:
    if mode == "all":
        query_name = {
            "artist": "all_artist_ids",
            "album": "all_release_group_ids",
            "label": "all_label_ids",
        }[kind]
        rows = await db.fetch(query(query_name))
    elif mode == "since":
        moment = datetime.datetime.fromisoformat(since.replace("Z", "+00:00"))
        rows = await db.fetch(query(f"updated_{kind}s"), moment)
    else:
        return [line.strip() for line in sys.stdin if line.strip()]
    ids = {str(row["gid"]) for row in rows}
    if kind in ("album", "label") and mode == "since":
        from build import changed_album_classifications, connect, labels_missing_releases, work

        if (work / "build.duckdb").exists():
            with tempfile.TemporaryDirectory(dir=work) as directory:
                name, compare = (
                    ("album_classifications", changed_album_classifications) if kind == "album"
                    else ("label_release_pairs", labels_missing_releases)
                )
                snapshot = Path(directory) / f"{name}.csv"
                await db.copy_from_query(query(name), output=snapshot, format="csv")
                with connect() as con:
                    changed = compare(con, snapshot)
            print(f"found {len(changed - ids)} additional {kind}s from {name}", file=sys.stderr)
            ids.update(changed)
    return sorted(ids)


async def main() -> None:
    kind = sys.argv[1]
    mode = sys.argv[2] if len(sys.argv) > 2 else "stdin"
    if kind == "watermark":
        connection = await asyncpg.connect(DSN)
        print((await connection.fetchval("SELECT last_replication_date FROM replication_control")).isoformat())
        await connection.close()
        return
    async with asyncpg.create_pool(DSN,
                                   min_size=1, max_size=2, command_timeout=600) as db:
        ids = await ids_for(db, kind, mode, sys.argv[3] if len(sys.argv) > 3 else None)
        print(f"exporting {len(ids)} {kind}s", file=sys.stderr, flush=True)
        exporter = {"artist": export_artists, "album": export_albums, "label": export_labels}[kind]
        await exporter(db, ids)
    sys.stdout.flush()


if __name__ == "__main__":
    asyncio.run(main())
