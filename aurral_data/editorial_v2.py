import hashlib
import json
import os
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import duckdb

from editorial import CatalogWriter, friday
from editorial_generators import (
    EditorialItem,
    _table_exists,
    city_scene_editions,
    craft_editions,
    label_editions,
    mood_editions,
    movement_editions,
    prepare_editorial_views,
    pulse_editions,
    reference_editions,
    women_editions,
    credit_editions,
)
from editorial_meta import EditorialMetaPaths, load_editorial_meta
from editorial_recipes import CHANNELS
from editorial_tracks import (
    build_editorial_tracks,
    load_recording_audio,
    load_related_graph,
    playlist_energy_valence,
    signature_artists,
)
from playlist_pools import Genre
from worlds import CATALOG_PATH, world_editions


def period_for(item: EditorialItem, day: date) -> str:
    if item.rotation_kind == "final" or (item.year and item.year < day.year):
        return "final"
    if item.rotation_kind == "daily" or item.archetype == "now":
        return day.isoformat()
    if item.rotation_kind == "weekly":
        return friday(day).isoformat()
    return day.strftime("%Y-%m")


def is_spotlight(summary: dict, day: date) -> bool:
    md = day.month * 100 + day.day
    if "year" in summary:
        return (
            (day.month == 12 and summary["year"] == day.year)
            or (md <= 114 and summary["year"] == day.year - 1)
        )
    return {
        "christmas": 1120 <= md <= 1226,
        "halloween": 1001 <= md <= 1031,
        "summer": 601 <= md <= 831,
        "autumn": 901 <= md <= 1119,
        "winter": md >= 1227 or md <= 228,
        "spring": 301 <= md <= 531,
    }.get(summary.get("season"), False)


def _compute_related(
    entries: dict[str, dict],
    tracks_by_id: dict[str, list[dict]],
    limit: int = 10,
) -> dict[str, list[str]]:
    artist_sets: dict[str, set[str]] = {}
    rec_sets: dict[str, set[str]] = {}
    artist_index: dict[str, list[str]] = defaultdict(list)
    facet_index: dict[tuple[str, str], list[str]] = defaultdict(list)

    for pid, summary in entries.items():
        tracks = tracks_by_id[pid]
        aids = {t["artistId"] for t in tracks if t.get("artistId")}
        rids = {t["recordingId"] for t in tracks if t.get("recordingId")}
        artist_sets[pid] = aids
        rec_sets[pid] = rids
        for aid in aids:
            artist_index[aid].append(pid)
        for ch in summary.get("channels") or ():
            for mood in summary.get("moods") or ():
                facet_index[(ch, mood)].append(pid)

    result: dict[str, list[str]] = {}
    for pid, summary in entries.items():
        aids = artist_sets[pid]
        rids = rec_sets[pid]
        cand_overlap: Counter[str] = Counter()
        for aid in aids:
            for other in artist_index[aid]:
                if other != pid:
                    cand_overlap[other] += 1
        candidates = {other for other, cnt in cand_overlap.items() if cnt >= 2}
        if len(candidates) < limit:
            for ch in summary.get("channels") or ():
                for mood in summary.get("moods") or ():
                    for other in facet_index[(ch, mood)]:
                        if other != pid:
                            candidates.add(other)
        if len(candidates) < limit:
            for other, cnt in cand_overlap.items():
                if cnt >= 1:
                    candidates.add(other)

        moods_a = set(summary.get("moods") or ())
        ch_a = set(summary.get("channels") or ())
        genres_a = set(summary.get("genres") or ())
        arch_a = summary.get("archetype")

        scored: list[tuple[float, str]] = []
        for other in candidates:
            os = entries[other]
            oa = artist_sets[other]
            or_ = rec_sets[other]
            a_jac = len(aids & oa) / max(1, len(aids | oa))
            r_jac = len(rids & or_) / max(1, len(rids | or_))
            g_b = set(os.get("genres") or ())
            g_jac = len(genres_a & g_b) / max(1, len(genres_a | g_b)) if (genres_a and g_b) else 0.0
            m_ov = len(moods_a & set(os.get("moods") or ()))
            c_ov = len(ch_a & set(os.get("channels") or ()))
            score = (
                5.0 * a_jac
                + 3.0 * r_jac
                + 1.5 * g_jac
                + 1.2 * m_ov
                + 0.8 * c_ov
                + (0.3 if os.get("archetype") != arch_a else 0.0)
                + (0.2 if os.get("tier", 3) <= 2 else 0.0)
            )
            if score > 0:
                scored.append((score, other))
        scored.sort(key=lambda pair: (-pair[0], pair[1]))
        result[pid] = [other for _, other in scored[:limit]]
    return result


class EditorialCatalog:
    def __init__(
        self,
        publisher: CatalogWriter,
        today: date,
        artist_images: dict[str, str | None],
    ):
        self.publisher = publisher
        self.today = today
        self.artist_images = artist_images
        self.entries: dict[str, dict] = {}
        self.tracks_by_id: dict[str, list[dict]] = {}
        self.members: dict[str, dict[str, str]] = defaultdict(dict)
        self.used_images: set[str] = set()
        self.state = publisher.state
        self.saved = self.state.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'editorial_v2_editions'"
        ).fetchone() is not None
        if not publisher.dry_run:
            self.state.execute("""
                CREATE TABLE IF NOT EXISTS editorial_v2_editions (
                    id TEXT PRIMARY KEY,
                    period TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    tracks TEXT NOT NULL
                )
            """)

    def _pick_image(self, item: EditorialItem) -> str | None:
        if item.image and item.image not in self.used_images:
            self.used_images.add(item.image)
            return item.image

        album_covers = [t["cover"] for t in item.tracks if t.get("cover")]
        portraits = [
            self.artist_images[t["artistId"]]
            for t in item.tracks
            if self.artist_images.get(t["artistId"])
        ]
        ordered_pools = (album_covers, portraits) if item.prefer_album_cover else (portraits, album_covers)

        for pool in ordered_pools:
            for url in pool:
                if url not in self.used_images:
                    self.used_images.add(url)
                    return url

        if item.image:
            return item.image
        for pool in ordered_pools:
            if pool:
                return pool[0]
        return None

    def add(self, item: EditorialItem) -> None:
        if item.id in self.entries:
            return
        window = period_for(item, self.today)
        prior = (
            self.state.execute(
                "SELECT period, summary, tracks FROM editorial_v2_editions WHERE id = ?",
                (item.id,),
            ).fetchone()
            if self.saved
            else None
        )
        force_refresh = os.environ.get("REFRESH_EDITORIAL") == "1"
        if prior and not force_refresh and (prior[0] == window or window == "final"):
            summary = json.loads(prior[1])
            tracks = json.loads(prior[2])
            if summary.get("image"):
                self.used_images.add(summary["image"])
            before = json.dumps(summary, sort_keys=True, ensure_ascii=False)
            summary["name"] = item.name
            summary["description"] = item.description
            summary["tier"] = item.tier
            summary["channels"] = item.channels
            summary["moods"] = item.moods
            summary["moments"] = item.moments
            if item.region:
                summary["region"] = item.region
            elif "region" in summary and item.region is None:
                summary.pop("region", None)
            if item.energy is not None:
                summary["energy"] = item.energy
            if item.valence is not None:
                summary["valence"] = item.valence
            if json.dumps(summary, sort_keys=True, ensure_ascii=False) != before:
                self.save(window, summary, tracks, str(summary.get("version") or ""))
            else:
                self._stage(summary, tracks)
            return

        if not item.tracks:
            return

        image = self._pick_image(item)
        summary: dict[str, object] = {
            "id": item.id,
            "name": item.name,
            "description": item.description,
            "archetype": item.archetype,
            "tier": item.tier,
            "channels": item.channels,
            "moods": item.moods,
            "moments": item.moments,
            "genres": item.genres,
            "sigArtists": signature_artists(item.tracks, 6),
            "trackCount": len(item.tracks),
            "coverStyle": item.cover_style,
            "image": image,
        }
        if item.era:
            summary["era"] = item.era
        if item.region:
            summary["region"] = item.region
        if item.season:
            summary["season"] = item.season
        if item.year is not None:
            summary["year"] = item.year
        if item.decade is not None:
            summary["decade"] = item.decade
        if item.energy is not None:
            summary["energy"] = item.energy
        if item.valence is not None:
            summary["valence"] = item.valence

        self.save(window, summary, item.tracks, json.loads(prior[1]).get("version", "") if prior else "")

    def save(self, window: str, summary: dict, tracks: list[dict], prior_version: str) -> None:
        tracks_raw = json.dumps(tracks, separators=(",", ":"), ensure_ascii=False)
        fp_src = f"{summary['description']}\n{tracks_raw}".encode("utf-8")
        fingerprint = hashlib.sha256(fp_src).hexdigest()[:16]
        if prior_version[1:] == fingerprint:
            version = prior_version
        else:
            slot = (int(prior_version[0]) + 1) % 3 if prior_version else 0
            version = f"{slot}{fingerprint}"
        summary["version"] = version

        if not self.publisher.dry_run:
            self.state.execute(
                "INSERT OR REPLACE INTO editorial_v2_editions VALUES (?, ?, ?, ?)",
                (summary["id"], window, json.dumps(summary, ensure_ascii=False), tracks_raw),
            )
        self._stage(summary, tracks)

    def _stage(self, summary: dict, tracks: list[dict]) -> None:
        key = summary["id"]
        if is_spotlight(summary, self.today):
            summary["spotlight"] = True
        else:
            summary.pop("spotlight", None)
        self.entries[key] = summary
        self.tracks_by_id[key] = tracks

    def finish(self) -> None:
        if self.saved:
            for key, raw_summary, raw_tracks in self.state.execute(
                "SELECT id, summary, tracks FROM editorial_v2_editions WHERE id LIKE 'best-%' ORDER BY id"
            ):
                if key not in self.entries:
                    stored = json.loads(raw_summary)
                    if stored.get("year") and stored["year"] < self.today.year:
                        self._stage(stored, json.loads(raw_tracks))

        related_map = _compute_related(self.entries, self.tracks_by_id, limit=10)

        for key in sorted(self.entries):
            summary = self.entries[key]
            tracks = self.tracks_by_id[key]
            version = summary["version"]
            self.publisher.add(
                f"editorial/{key}/{version[0]}",
                {
                    "version": version,
                    "description": summary.get("description", ""),
                    "relatedIds": related_map.get(key, []),
                    "tracks": tracks,
                },
            )
            for track in tracks:
                aid = track.get("artistId")
                if aid:
                    self.members[aid][key] = version

        shards: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
        for mbid, links in sorted(self.members.items()):
            shards[mbid[:2]][mbid] = dict(sorted(links.items()))
        for prefix, links in sorted(shards.items()):
            self.publisher.add(f"editorial-artists/{prefix}", {"artists": links})

        all_moods = sorted({m for e in self.entries.values() for m in e.get("moods") or ()})
        all_moments = sorted({m for e in self.entries.values() for m in e.get("moments") or ()})
        ordered_playlists = [
            self.entries[key]
            for key in sorted(self.entries, key=lambda k: (self.entries[k]["tier"], k))
        ]
        self.publisher.add(
            "editorial",
            {
                "version": 2,
                "channels": [{"key": ch.key, "name": ch.name} for ch in CHANNELS],
                "moods": all_moods,
                "moments": all_moments,
                "playlists": ordered_playlists,
            },
        )


def build_and_publish_editorial_v2(
    con: duckdb.DuckDBPyConnection,
    publisher: CatalogWriter,
    today: date,
    pools: dict[str, Genre],
    recent_folder: Path,
    excluded: set[str],
    meta_paths: EditorialMetaPaths,
    related_edges_path: Path | None,
    work_dir: Path,
    *,
    worlds_catalog_path: Path | None = None,
) -> dict[str, int]:
    required = ("core", "recordings", "summaries", "recording_stats", "artist_stats")
    if not all(_table_exists(con, tbl) for tbl in required):
        return {}
    if con.execute("SELECT count(*) FROM recordings").fetchone()[0] == 0:
        return {}

    load_editorial_meta(con, meta_paths)
    build_editorial_tracks(con, today, excluded)
    prepare_editorial_views(con)

    related = load_related_graph(related_edges_path)
    audio = load_recording_audio(work_dir / "recording_audio.parquet", con=con)
    artist_images = dict(
        con.execute("SELECT id::VARCHAR, image FROM core WHERE image IS NOT NULL").fetchall()
    )

    resolved_catalog_path = worlds_catalog_path if worlds_catalog_path is not None else CATALOG_PATH
    evidence_path = work_dir / "worlds_evidence.jsonl"

    all_items: list[EditorialItem] = []
    all_items.extend(pulse_editions(con, today, recent_folder, excluded, related))
    all_items.extend(mood_editions(con, today, related, audio=audio))
    all_items.extend(label_editions(con, today, related))
    all_items.extend(city_scene_editions(con, today, related))
    all_items.extend(credit_editions(con, today, related))
    all_items.extend(movement_editions(con, today, related))
    all_items.extend(women_editions(con, today, related))
    all_items.extend(craft_editions(con, today, related))
    all_items.extend(reference_editions(pools, today, related))
    all_items.extend(
        world_editions(
            con,
            today,
            related,
            audio=audio,
            catalog_path=resolved_catalog_path,
            evidence_path=evidence_path,
        )
    )

    related.clear()
    if audio:
        for item in all_items:
            if item.energy is None or item.valence is None:
                energy, valence = playlist_energy_valence(item.tracks, audio)
                item.energy = energy
                item.valence = valence
    audio = {}

    all_items.sort(key=lambda item: (item.tier, item.id))
    catalog = EditorialCatalog(publisher, today, artist_images)
    for item in all_items:
        catalog.add(item)
    catalog.finish()

    return dict(Counter(entry["archetype"] for entry in catalog.entries.values()))
