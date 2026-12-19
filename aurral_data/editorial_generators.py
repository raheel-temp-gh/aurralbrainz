import math
import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import duckdb

from acoustic import energy_valence, score_audio_for_moods
from editorial import friday
from editorial_recipes import (
    CHANNELS,
    CITY_SCENES,
    CONGLOMERATE_LABELS,
    CRAFT_RECIPES,
    HERITAGE_LABEL_ALLOWLIST,
    MOOD_RECIPES,
    MOVEMENTS,
    WOMEN_CHANNELS,
    channels_for_genres,
)
from editorial_tracks import clean_title_key, curate_tracklist, to_track_dict
from genres import genre_key
from listenbrainz.recent import weekly_audience
from playlist_pools import Genre
from songs import NOISE_TITLE_PATTERN, REISSUE_TITLE_PATTERN, song_key

LABEL_SUFFIX_RE = re.compile(
    r"\s+(?:records?|recordings?|record\s+co\.?|recording\s+co\.?|entertainment|music\s+group|music)$",
    re.I,
)
TOP_YEAR_CHANNELS = (
    "pop", "rock", "indie-alternative", "hip-hop", "r-b", "soul-funk",
    "electronic", "dance-club", "jazz", "folk-acoustic", "metal", "country-americana",
)
TRACK_SELECT = """
    t.recording_id, t.artist_id, t.artist_name, t.genres, t.title, t.duration_ms,
    t.album_id_str, t.album_title, t.cover, t.year, t.listeners
"""


@dataclass
class EditorialItem:
    id: str
    name: str
    description: str
    archetype: str
    tier: int
    channels: list[str]
    tracks: list[dict]
    moods: list[str] = field(default_factory=list)
    moments: list[str] = field(default_factory=list)
    genres: list[str] = field(default_factory=list)
    era: list[int] | None = None
    region: str | None = None
    season: str | None = None
    year: int | None = None
    decade: int | None = None
    energy: int | None = None
    valence: int | None = None
    cover_style: str = "scene"
    prefer_album_cover: bool = True
    image: str | None = None
    rotation_kind: str = "monthly"


def _table_exists(con: duckdb.DuckDBPyConnection, name: str) -> bool:
    return con.execute(
        "SELECT 1 FROM duckdb_tables() WHERE table_name = ? LIMIT 1", [name]
    ).fetchone() is not None


def _row_to_track(row: tuple) -> dict:
    return to_track_dict({
        "recordingId": row[0],
        "artistId": row[1],
        "artistName": row[2],
        "genres": row[3] or [],
        "title": row[4],
        "durationMs": row[5],
        "albumId": row[6],
        "albumTitle": row[7],
        "cover": row[8],
        "year": row[9],
        "listeners": row[10],
    })


def era_bounds(tracks: list[dict], fallback: tuple[int, int] | None = None) -> list[int] | None:
    years = sorted(y for t in tracks if isinstance((y := t.get("year")), int) and 1900 <= y <= 2100)
    if len(years) >= 5:
        lo = years[int(len(years) * 0.15)]
        hi = years[min(len(years) - 1, int(len(years) * 0.85))]
        return [lo, hi]
    if years:
        return [years[0], years[-1]]
    return list(fallback) if fallback else None


def top_genres(tracks: list[dict], limit: int = 5) -> list[str]:
    counts: Counter[str] = Counter()
    for track in tracks:
        for genre in track.get("genres") or []:
            key = genre_key(genre)
            if key:
                counts[key] += 1
    return [g for g, _ in counts.most_common(limit)]


def _join_names(names: list[str], limit: int = 3) -> str:
    picked = [n for n in names if n][:limit]
    if not picked:
        return ""
    if len(picked) == 1:
        return picked[0]
    if len(picked) == 2:
        return f"{picked[0]} and {picked[1]}"
    return f"{', '.join(picked[:-1])}, and {picked[-1]}"


def trim_description(text: str, max_len: int = 85) -> str:
    clean = " ".join(text.split())
    if len(clean) <= max_len:
        return clean
    cut = clean[: max_len - 1].rsplit(" ", 1)[0].rstrip(",;:")
    return f"{cut}."


def fit_artist_description(prefix: str, names: list[str], max_len: int = 85) -> str:
    cleaned = [" ".join(n.split()) for n in names if n and n.strip()]
    for count in (3, 2, 1):
        if len(cleaned) >= count:
            candidate = f"{prefix} {_join_names(cleaned, count)}."
            if len(candidate) <= max_len:
                return candidate
    return trim_description(f"{prefix} {cleaned[0]}." if cleaned else f"{prefix}.", max_len)


def _featured_artists(tracks: list[dict], limit: int = 3) -> list[str]:
    ranked = sorted(tracks, key=lambda t: (-t.get("listeners", 0), t["recordingId"]))
    out: list[str] = []
    seen: set[str] = set()
    for t in ranked:
        name = t.get("artistName")
        if name and name not in seen:
            seen.add(name)
            out.append(name)
            if len(out) == limit:
                break
    return out


FEMALE_VOCAL_TAGS = (
    "female vocals",
    "female vocalists",
    "female fronted",
    "female vocalist",
    "female fronted rock",
    "female fronted metal",
    "frontwoman",
    "all-female",
    "girl band",
)


def prepare_editorial_views(con: duckdb.DuckDBPyConnection) -> None:
    raw_genres = [
        row[0] for row in con.execute("SELECT DISTINCT unnest(genres) FROM editorial_tracks").fetchall()
        if row[0]
    ]
    con.execute("CREATE OR REPLACE TEMP TABLE ed_genre_slug (raw VARCHAR, slug VARCHAR)")
    if raw_genres:
        con.executemany(
            "INSERT INTO ed_genre_slug VALUES (?, ?)",
            [(raw, genre_key(raw)) for raw in raw_genres if genre_key(raw)],
        )
    con.execute("""
        CREATE OR REPLACE TEMP TABLE ed_artist_genre_keys AS
        SELECT DISTINCT t.artist, s.slug
        FROM (SELECT DISTINCT artist, unnest(genres) AS raw FROM editorial_tracks) t
        JOIN ed_genre_slug s ON s.raw = t.raw
    """)
    if _table_exists(con, "ed_artist_meta") and _table_exists(con, "ed_area_containment"):
        con.execute("""
            CREATE OR REPLACE TEMP TABLE ed_artist_areas AS
            WITH active AS (SELECT DISTINCT artist FROM editorial_tracks),
            direct AS (
                SELECT m.artist, lower(trim(m.begin_area_name)) AS area_key, 1 AS exact
                FROM ed_artist_meta m JOIN active a USING (artist)
                WHERE m.begin_area_name IS NOT NULL AND length(trim(m.begin_area_name)) > 0
                UNION ALL
                SELECT m.artist, lower(trim(m.area_name)) AS area_key, 1 AS exact
                FROM ed_artist_meta m JOIN active a USING (artist)
                WHERE m.area_name IS NOT NULL AND length(trim(m.area_name)) > 0
            ), contained AS (
                SELECT m.artist, lower(trim(ac.parent_name)) AS area_key, 0 AS exact
                FROM ed_artist_meta m JOIN active a USING (artist)
                JOIN ed_area_containment ac ON ac.descendant IN (m.begin_area_id, m.area_id)
                WHERE ac.parent_name IS NOT NULL AND length(trim(ac.parent_name)) > 0
            )
            SELECT artist, area_key, max(exact) AS exact
            FROM (SELECT * FROM direct UNION ALL SELECT * FROM contained)
            GROUP BY artist, area_key
        """)
    else:
        con.execute("CREATE OR REPLACE TEMP TABLE ed_artist_areas (artist UUID, area_key VARCHAR, exact INTEGER)")

    has_meta = _table_exists(con, "ed_artist_meta")
    has_tags = _table_exists(con, "ed_entity_tags")
    parts: list[str] = ["SELECT artist FROM ed_artist_genre_keys WHERE slug = 'riot-grrrl'"]
    params: dict[str, object] = {}
    if has_meta:
        parts.append("SELECT artist FROM ed_artist_meta WHERE gender = 'Female'")
    if has_tags:
        parts.append(
            "SELECT entity AS artist FROM ed_entity_tags WHERE kind = 'artist' AND lower(tag) IN (SELECT unnest($ftags::VARCHAR[]))"
        )
        params["ftags"] = list(FEMALE_VOCAL_TAGS)
    union_sql = " UNION ".join(parts)
    if has_meta:
        con.execute(
            f"""
            CREATE OR REPLACE TEMP TABLE ed_female_artists AS
            WITH candidates AS ({union_sql})
            SELECT c.artist
            FROM candidates c
            LEFT JOIN ed_artist_meta m ON m.artist = c.artist
            WHERE coalesce(m.gender, '') != 'Male'
            """,
            params,
        )
    else:
        con.execute(f"CREATE OR REPLACE TEMP TABLE ed_female_artists AS {union_sql}", params)


def _resolve_anchors(
    con: duckdb.DuckDBPyConnection,
    anchors_by_recipe: dict[str, tuple[tuple[str, str], ...]],
) -> dict[str, set[str]]:
    wanted: dict[tuple[str, str], list[str]] = defaultdict(list)
    artist_names: set[str] = set()
    for recipe_id, pairs in anchors_by_recipe.items():
        for artist, title in pairs:
            key = (artist.casefold().strip(), clean_title_key(title))
            wanted[key].append(recipe_id)
            artist_names.add(artist.casefold().strip())
    if not artist_names:
        return {}
    rows = con.execute("""
        SELECT recording_id, lower(trim(artist_name)), title, listeners
        FROM editorial_tracks
        WHERE lower(trim(artist_name)) IN (SELECT unnest($names::VARCHAR[]))
        ORDER BY listeners DESC, recording_id
    """, {"names": sorted(artist_names)}).fetchall()
    best: dict[tuple[str, str], str] = {}
    for rid, artist_cf, title, _ in rows:
        key = (artist_cf, clean_title_key(title))
        if key in wanted and key not in best:
            best[key] = rid
    resolved: dict[str, set[str]] = defaultdict(set)
    for key, rid in best.items():
        for recipe_id in wanted[key]:
            resolved[recipe_id].add(rid)
    return resolved


def _expand_graph(
    seeds: set[str],
    related: Mapping[str, Mapping[str, float]],
) -> dict[str, float]:
    scores: dict[str, float] = {}
    if not seeds or not related:
        return scores
    first_hop: dict[str, float] = {}
    for seed in seeds:
        for neighbor, weight in related.get(seed, {}).items():
            if neighbor in seeds:
                continue
            first_hop[neighbor] = first_hop.get(neighbor, 0.0) + float(weight)
    for rid, weight in first_hop.items():
        scores[rid] = scores.get(rid, 0.0) + weight
    top_first = sorted(first_hop.items(), key=lambda kv: -kv[1])[:120]
    for rid, w1 in top_first:
        for neighbor, w2 in related.get(rid, {}).items():
            if neighbor in seeds:
                continue
            scores[neighbor] = scores.get(neighbor, 0.0) + 0.35 * w1 * float(w2)
    return scores


def mood_editions(
    con: duckdb.DuckDBPyConnection,
    today: date,
    related: Mapping[str, Mapping[str, float]] | None = None,
    audio: Mapping[str, tuple[float, ...]] | None = None,
) -> list[EditorialItem]:
    week = friday(today).toordinal() // 7
    has_tags = _table_exists(con, "ed_entity_tags") and con.execute("SELECT count(*) FROM ed_entity_tags").fetchone()[0] > 0
    has_female = _table_exists(con, "ed_female_artists") and con.execute("SELECT count(*) FROM ed_female_artists").fetchone()[0] > 0
    resolved_anchors = _resolve_anchors(con, {r.id: r.anchors for r in MOOD_RECIPES if r.anchors})
    items: list[EditorialItem] = []

    for recipe in MOOD_RECIPES:
        if recipe.female_only and not has_female:
            continue
        anchors = resolved_anchors.get(recipe.id, set())
        graph_scores = _expand_graph(anchors, related or {})
        graph_ids = sorted(set(graph_scores) | anchors)
        tags_lower = [t.lower() for t in recipe.tags]
        genres_list = list(recipe.genres)
        excl_list = list(recipe.exclude_genres)

        clauses = ["t.is_studio", "NOT t.is_va", "NOT t.is_reissue"]
        audio_labels = (*recipe.moods, *recipe.moments)
        high_energy = any(m in ("workout", "rage", "party", "aggressive", "energetic") for m in audio_labels)
        if recipe.min_year is not None:
            clauses.append(f"t.year >= {int(recipe.min_year)}")
        if recipe.max_year is not None:
            clauses.append(f"t.year <= {int(recipe.max_year)}")
        if recipe.acoustic_only:
            clauses.append("t.is_acoustic_title")
        elif high_energy:
            clauses.append("NOT t.is_acoustic_title")
        if recipe.instrumental_only:
            clauses.append("t.is_instrumental_title")

        tag_cte = ""
        tag_join = ""
        tag_expr = "0.0"
        if has_tags and tags_lower:
            tag_cte = """
                tag_hits AS (
                    SELECT recording, sum(w) AS tag_weight FROM (
                        SELECT t.recording, et.count::DOUBLE * 3.0 AS w
                        FROM editorial_tracks t JOIN ed_entity_tags et ON et.kind = 'recording' AND et.entity = t.recording
                        WHERE et.tag IN (SELECT unnest($tags::VARCHAR[]))
                        UNION ALL
                        SELECT t.recording, et.count::DOUBLE * 1.8 AS w
                        FROM editorial_tracks t JOIN ed_entity_tags et ON et.kind = 'release_group' AND et.entity = t.album_id
                        WHERE et.tag IN (SELECT unnest($tags::VARCHAR[]))
                        UNION ALL
                        SELECT t.recording, et.count::DOUBLE AS w
                        FROM editorial_tracks t JOIN ed_entity_tags et ON et.kind = 'artist' AND et.entity = t.artist
                        WHERE et.tag IN (SELECT unnest($tags::VARCHAR[]))
                    ) GROUP BY recording
                ),
            """
            tag_join = "LEFT JOIN tag_hits th ON th.recording = t.recording"
            tag_expr = "coalesce(th.tag_weight, 0.0)"

        match_parts: list[str] = []
        if genres_list:
            match_parts.append("coalesce(gm.genre_hits, 0) > 0")
        if graph_ids:
            match_parts.append("t.recording_id IN (SELECT unnest($graph_ids::VARCHAR[]))")
        if has_tags and tags_lower and (recipe.season == "christmas" or not genres_list):
            match_parts.append(f"{tag_expr} > 0")
        if not match_parts:
            continue

        excl_clause = ""
        if excl_list:
            excl_clause = """
                AND NOT EXISTS (
                    SELECT 1 FROM ed_artist_genre_keys ex
                    WHERE ex.artist = t.artist AND ex.slug IN (SELECT unnest($excl::VARCHAR[]))
                )
            """

        params: dict[str, object] = {"genres": genres_list}
        if has_tags and tags_lower:
            params["tags"] = tags_lower
        if excl_list:
            params["excl"] = excl_list
        if graph_ids:
            params["graph_ids"] = graph_ids

        female_join = "JOIN ed_female_artists fa ON fa.artist = t.artist" if recipe.female_only else ""
        graph_order = "(t.recording_id IN (SELECT unnest($graph_ids::VARCHAR[]))) DESC," if graph_ids else ""
        rows = con.execute(f"""
            WITH {tag_cte}
            genre_hits AS (
                SELECT artist, count(*) AS genre_hits
                FROM ed_artist_genre_keys
                WHERE slug IN (SELECT unnest($genres::VARCHAR[]))
                GROUP BY artist
            )
            SELECT {TRACK_SELECT},
                   coalesce(gm.genre_hits, 0) AS genre_hits,
                   {tag_expr} AS tag_weight
            FROM editorial_tracks t
            {female_join}
            LEFT JOIN genre_hits gm ON gm.artist = t.artist
            {tag_join}
            WHERE {' AND '.join(clauses)}
              AND ({' OR '.join(match_parts)})
              {excl_clause}
            QUALIFY row_number() OVER (
                PARTITION BY t.artist
                ORDER BY {graph_order} ({tag_expr} > 0) DESC, t.listeners DESC, t.recording_id
            ) <= 5
            ORDER BY {graph_order} ({tag_expr} > 0) DESC, gm.genre_hits DESC NULLS LAST, t.listeners DESC, t.recording_id
            LIMIT 1200
        """, params).fetchall()

        candidates: list[tuple[float, dict]] = []
        audio_outliers: list[tuple[float, dict]] = []
        has_rich_signal = bool(anchors or (has_tags and tags_lower) or audio)
        is_workout_or_rage = "workout" in recipe.moments or "rage" in recipe.moments
        is_party = "party" in recipe.moments
        is_sleep = "sleep" in recipe.moments
        for row in rows:
            track = _row_to_track(row)
            rid = track["recordingId"]
            g_hits = int(row[11] or 0)
            t_weight = float(row[12] or 0.0)
            g_score = graph_scores.get(rid, 0.0)
            is_anchor = rid in anchors
            audio_vec = audio.get(rid) if audio else None
            audio_fit = score_audio_for_moods(audio_vec, audio_labels) if audio_vec else 0.0

            score = (
                (26.0 if is_anchor else 0.0)
                + 14.0 * math.log1p(g_score * 10.0)
                + 5.0 * math.log1p(t_weight)
                + 10.0 * audio_fit
                + 3.0 * min(g_hits, 3)
            )
            pop = math.log1p(track["listeners"])
            if has_rich_signal and not is_anchor and g_score == 0.0 and t_weight == 0.0 and audio_vec is None:
                score += pop * 0.35
            else:
                score += pop

            is_outlier = False
            if audio_vec is not None and not is_anchor:
                track_energy, _ = energy_valence(audio_vec)
                if (
                    audio_fit < -0.20
                    or (is_workout_or_rage and track_energy < 40)
                    or (is_party and track_energy < 35)
                    or (is_sleep and track_energy > 35)
                ):
                    is_outlier = True
            if is_outlier:
                audio_outliers.append((score - 20.0, track))
            else:
                candidates.append((score, track))

        arc = "wave"
        if recipe.moments and recipe.moments[0] == "workout":
            arc = "ramp"
        elif "sleep" in recipe.moments:
            arc = "settle"
        elif "focus" in recipe.moments:
            arc = "steady"

        unique_artists = len({t["artistId"] for _, t in candidates})
        if unique_artists < recipe.size and audio_outliers:
            candidates.extend(audio_outliers)
            audio_outliers = []

        tracks = curate_tracklist(
            candidates,
            size=recipe.size,
            min_size=min(30, recipe.size),
            key=recipe.id,
            rotation_bucket=week,
            related=related,
            audio=audio,
            energy_arc=arc,
        )
        if not tracks and audio_outliers:
            tracks = curate_tracklist(
                candidates + audio_outliers,
                size=recipe.size,
                min_size=min(30, recipe.size),
                key=recipe.id,
                rotation_bucket=week,
                related=related,
                audio=audio,
                energy_arc=arc,
            )
        if not tracks:
            continue
        items.append(EditorialItem(
            id=recipe.id,
            name=recipe.name,
            description=trim_description(recipe.description),
            archetype=recipe.archetype,
            tier=recipe.tier,
            channels=list(recipe.channels),
            tracks=tracks,
            moods=list(recipe.moods),
            moments=list(recipe.moments),
            genres=top_genres(tracks),
            era=era_bounds(tracks),
            season=recipe.season,
            cover_style=recipe.cover_style,
            prefer_album_cover=True,
            rotation_kind="weekly" if recipe.archetype in ("mood", "moment") else "monthly",
        ))
    return items


def _is_conglomerate_label(name: str) -> bool:
    norm = " ".join(name.lower().split())
    if norm in HERITAGE_LABEL_ALLOWLIST:
        return False
    stripped = LABEL_SUFFIX_RE.sub("", norm).strip()
    if stripped in HERITAGE_LABEL_ALLOWLIST:
        return False
    return any(token in norm for token in CONGLOMERATE_LABELS)


def _display_label_name(name: str) -> str:
    trimmed = " ".join(name.split())
    shorter = LABEL_SUFFIX_RE.sub("", trimmed).strip()
    return shorter if len(shorter) >= 3 else trimmed


def label_editions(
    con: duckdb.DuckDBPyConnection,
    today: date,
    related: Mapping[str, Mapping[str, float]] | None = None,
    limit: int = 180,
) -> list[EditorialItem]:
    if not (_table_exists(con, "labels") and _table_exists(con, "label_releases")):
        return []
    month = today.year * 12 + today.month
    label_rows = con.execute("""
        SELECT l.id::VARCHAR, l.name, l.country,
               count(DISTINCT t.artist) AS artist_count,
               sum(t.listeners) AS total_listeners
        FROM labels l
        JOIN label_releases lr ON lr.label = l.id
        JOIN editorial_tracks t ON t.album_id = lr.rg
        WHERE t.is_studio AND NOT t.is_va AND NOT t.is_reissue
          AND length(trim(coalesce(l.name, ''))) > 0
        GROUP BY l.id, l.name, l.country
        HAVING count(DISTINCT t.artist) >= 25
        ORDER BY total_listeners DESC
        LIMIT 800
    """).fetchall()
    if not label_rows:
        return []

    filtered = []
    for lid, name, country, artist_count, total_listeners in label_rows:
        norm = " ".join(name.lower().split())
        is_heritage = norm in HERITAGE_LABEL_ALLOWLIST or LABEL_SUFFIX_RE.sub("", norm).strip() in HERITAGE_LABEL_ALLOWLIST
        if _is_conglomerate_label(name):
            continue
        if not is_heritage and artist_count < 30:
            continue
        rank_score = (35.0 if is_heritage else 0.0) + math.log1p(total_listeners or 0) * math.sqrt(artist_count)
        filtered.append((rank_score, is_heritage, lid, name, country, artist_count))
    filtered.sort(key=lambda item: -item[0])

    selected_ids = [item[2] for item in filtered[: limit * 2]]
    if not selected_ids:
        return []

    track_rows = con.execute(f"""
        WITH ranked AS (
            SELECT lr.label::VARCHAR AS label_id, {TRACK_SELECT},
                   row_number() OVER (PARTITION BY lr.label, t.artist ORDER BY t.listeners DESC, t.recording_id) AS artist_rank
            FROM label_releases lr
            JOIN editorial_tracks t ON t.album_id = lr.rg
            WHERE lr.label::VARCHAR IN (SELECT unnest($ids::VARCHAR[]))
              AND t.is_studio AND NOT t.is_va AND NOT t.is_reissue
        )
        SELECT * FROM ranked
        WHERE artist_rank <= 2
        ORDER BY label_id, listeners DESC, recording_id
    """, {"ids": selected_ids}).fetchall()

    by_label: dict[str, list[dict]] = defaultdict(list)
    for row in track_rows:
        by_label[row[0]].append(_row_to_track(row[1:12]))

    items: list[EditorialItem] = []
    used_ids: set[str] = set()
    for _, is_heritage, lid, name, country, _ in filtered:
        if len(items) >= limit:
            break
        pool = by_label.get(lid, [])
        if not pool:
            continue
        artist_genres: dict[str, set[str]] = defaultdict(set)
        for track in pool:
            for g in track.get("genres") or []:
                slug = genre_key(g)
                if slug:
                    artist_genres[track["artistId"]].add(slug)
        if not is_heritage and artist_genres:
            g_counts = Counter(g for gs in artist_genres.values() for g in gs)
            top3 = {g for g, _ in g_counts.most_common(3)}
            coherent = sum(1 for gs in artist_genres.values() if gs & top3)
            if coherent / len(artist_genres) < 0.30:
                continue

        unique_artists = len({t["artistId"] for t in pool})
        max_per = 1 if unique_artists >= 40 else 2
        display = _display_label_name(name)
        base_slug = f"label-{genre_key(display) or lid[:8]}"
        playlist_id = base_slug
        if playlist_id in used_ids:
            suffix = genre_key(country or "") or lid[:6]
            playlist_id = f"{base_slug}-{suffix}"
        if playlist_id in used_ids:
            playlist_id = f"{base_slug}-{lid[:6]}"
        used_ids.add(playlist_id)

        candidates = [(math.log1p(t["listeners"]) + 1.0, t) for t in pool]
        tracks = curate_tracklist(
            candidates,
            size=45,
            min_size=25,
            key=playlist_id,
            rotation_bucket=month,
            max_per_artist=max_per,
            related=related,
        )
        if not tracks:
            continue
        g_slugs = top_genres(tracks, 4)
        ch = channels_for_genres(g_slugs, 2) or ["indie-alternative"]
        lead_names = _featured_artists(tracks, 3)
        raw_top_genres = [
            g for g, _ in Counter(
                g for t in tracks for g in (t.get("genres") or [])
            ).most_common(2)
        ]
        genre_label = " & ".join(raw_top_genres) if raw_top_genres else "Catalog picks"
        desc = fit_artist_description(f"{genre_label} from", lead_names)
        items.append(EditorialItem(
            id=playlist_id,
            name=f"Sound of {display}",
            description=desc,
            archetype="label",
            tier=1 if (is_heritage or len(items) < 40) else 2,
            channels=ch,
            tracks=tracks,
            genres=g_slugs,
            era=era_bounds(tracks),
            region=country or None,
            cover_style="label",
            prefer_album_cover=True,
            rotation_kind="monthly",
        ))
    return items


def city_scene_editions(
    con: duckdb.DuckDBPyConnection,
    today: date,
    related: Mapping[str, Mapping[str, float]] | None = None,
) -> list[EditorialItem]:
    if con.execute("SELECT count(*) FROM ed_artist_areas").fetchone()[0] == 0:
        return []
    month = today.year * 12 + today.month
    items: list[EditorialItem] = []
    for idx, recipe in enumerate(CITY_SCENES):
        area_keys = [a.lower().strip() for a in recipe.areas]
        genre_clause = ""
        if recipe.genres:
            genre_clause = """
                AND EXISTS (
                    SELECT 1 FROM ed_artist_genre_keys gk
                    WHERE gk.artist = t.artist AND gk.slug IN (SELECT unnest($genres::VARCHAR[]))
                )
            """
        params: dict[str, object] = {"areas": area_keys}
        if recipe.genres:
            params["genres"] = list(recipe.genres)
        rows = con.execute(f"""
            WITH local_artists AS (
                SELECT artist, max(exact) AS exact
                FROM ed_artist_areas
                WHERE area_key IN (SELECT unnest($areas::VARCHAR[]))
                GROUP BY artist
            )
            SELECT {TRACK_SELECT}, la.exact
            FROM editorial_tracks t
            JOIN local_artists la ON la.artist = t.artist
            WHERE t.is_studio AND NOT t.is_va AND NOT t.is_reissue
              {genre_clause}
            ORDER BY t.listeners DESC, la.exact DESC, t.recording_id
            LIMIT 800
        """, params).fetchall()
        candidates = [
            (math.log1p(row[10] or 0) + (1.5 if row[11] else 0.0), _row_to_track(row))
            for row in rows
        ]
        tracks = curate_tracklist(
            candidates,
            size=recipe.size,
            min_size=25,
            key=recipe.id,
            rotation_bucket=month,
            related=related,
        )
        if not tracks:
            continue
        items.append(EditorialItem(
            id=recipe.id,
            name=recipe.name,
            description=trim_description(recipe.description),
            archetype="city",
            tier=1 if idx < 22 else 2,
            channels=list(recipe.channels),
            tracks=tracks,
            genres=top_genres(tracks),
            era=era_bounds(tracks),
            region=recipe.areas[0],
            cover_style="scene",
            prefer_album_cover=True,
            rotation_kind="monthly",
        ))
    return items


def credit_editions(
    con: duckdb.DuckDBPyConnection,
    today: date,
    related: Mapping[str, Mapping[str, float]] | None = None,
    producer_limit: int = 80,
    composer_limit: int = 30,
) -> list[EditorialItem]:
    if not _table_exists(con, "ed_credits") or con.execute("SELECT count(*) FROM ed_credits").fetchone()[0] == 0:
        return []
    month = today.year * 12 + today.month
    items: list[EditorialItem] = []
    used_ids: set[str] = set()

    producer_rows = con.execute("""
        SELECT c.artist_id, arg_max(c.credit_name, t.listeners) AS name,
               count(DISTINCT t.artist) FILTER (WHERE t.artist_id <> c.artist_id) AS other_artists,
               sum(t.listeners) AS total_listeners
        FROM ed_credits c
        JOIN editorial_tracks t ON t.recording = c.recording
        WHERE c.role = 'producer'
          AND t.is_studio AND NOT t.is_va AND NOT t.is_reissue
          AND length(trim(coalesce(c.credit_name, ''))) > 0
        GROUP BY c.artist_id
        HAVING count(DISTINCT t.artist) FILTER (WHERE t.artist_id <> c.artist_id) >= 20
        ORDER BY ln(1 + sum(t.listeners)) * count(DISTINCT t.artist) FILTER (WHERE t.artist_id <> c.artist_id) DESC
        LIMIT ?
    """, [producer_limit * 2]).fetchall()

    if producer_rows:
        producer_ids = [r[0] for r in producer_rows]
        portraits = dict(con.execute(
            "SELECT id::VARCHAR, image FROM core WHERE id::VARCHAR IN (SELECT unnest($ids::VARCHAR[])) AND image IS NOT NULL",
            {"ids": producer_ids},
        ).fetchall())
        track_rows = con.execute(f"""
            SELECT c.artist_id AS credit_id, {TRACK_SELECT}
            FROM ed_credits c
            JOIN editorial_tracks t ON t.recording = c.recording
            WHERE c.role = 'producer'
              AND c.artist_id IN (SELECT unnest($ids::VARCHAR[]))
              AND t.is_studio AND NOT t.is_va AND NOT t.is_reissue
            ORDER BY c.artist_id, t.listeners DESC, t.recording_id
        """, {"ids": producer_ids}).fetchall()
        by_prod: dict[str, list[dict]] = defaultdict(list)
        for row in track_rows:
            by_prod[row[0]].append(_row_to_track(row[1:12]))

        prod_count = 0
        for pid, name, _, _ in producer_rows:
            if prod_count >= producer_limit:
                break
            pool = by_prod.get(pid, [])
            if not pool:
                continue
            slug = f"producer-{genre_key(name) or pid[:8]}"
            if slug in used_ids:
                slug = f"{slug}-{pid[:6]}"
            used_ids.add(slug)
            candidates = [
                (math.log1p(t["listeners"]) + (1.0 if t["artistId"] != pid else 0.0), t)
                for t in pool
            ]
            tracks = curate_tracklist(
                candidates,
                size=40,
                min_size=20,
                key=slug,
                rotation_bucket=month,
                max_per_artist=2,
                related=related,
            )
            if not tracks:
                continue
            g_slugs = top_genres(tracks, 4)
            lead_names = _featured_artists([t for t in tracks if t["artistId"] != pid] or tracks, 3)
            items.append(EditorialItem(
                id=slug,
                name=f"Produced by {name}",
                description=fit_artist_description("Behind the boards for", lead_names),
                archetype="producer",
                tier=1 if prod_count < 25 else 2,
                channels=channels_for_genres(g_slugs, 2) or ["pop"],
                tracks=tracks,
                genres=g_slugs,
                era=era_bounds(tracks),
                cover_style="label",
                prefer_album_cover=False,
                image=portraits.get(pid),
                rotation_kind="monthly",
            ))
            prod_count += 1

    composer_rows = con.execute("""
        SELECT c.artist_id, arg_max(c.credit_name, t.listeners) AS name,
               count(DISTINCT t.recording) AS track_count,
               sum(t.listeners) AS total_listeners
        FROM ed_credits c
        JOIN editorial_tracks t ON t.recording = c.recording
        WHERE c.role = 'composer'
          AND NOT t.is_va AND NOT t.is_reissue
          AND (
              t.is_soundtrack
              OR EXISTS (
                  SELECT 1 FROM ed_artist_genre_keys gk
                  WHERE gk.artist = t.artist
                    AND gk.slug IN ('soundtrack', 'film-score', 'video-game-music', 'classical', 'modern-classical', 'contemporary-classical', 'orchestral')
              )
          )
          AND length(trim(coalesce(c.credit_name, ''))) > 0
        GROUP BY c.artist_id
        HAVING count(DISTINCT t.recording) >= 25
        ORDER BY sum(t.listeners) DESC
        LIMIT ?
    """, [composer_limit * 2]).fetchall()

    if composer_rows:
        comp_ids = [r[0] for r in composer_rows]
        track_rows = con.execute(f"""
            SELECT c.artist_id AS credit_id, {TRACK_SELECT}
            FROM ed_credits c
            JOIN editorial_tracks t ON t.recording = c.recording
            WHERE c.role = 'composer'
              AND c.artist_id IN (SELECT unnest($ids::VARCHAR[]))
              AND NOT t.is_va AND NOT t.is_reissue
            ORDER BY c.artist_id, t.listeners DESC, t.recording_id
        """, {"ids": comp_ids}).fetchall()
        by_comp: dict[str, list[dict]] = defaultdict(list)
        for row in track_rows:
            by_comp[row[0]].append(_row_to_track(row[1:12]))

        comp_count = 0
        for cid, name, _, _ in composer_rows:
            if comp_count >= composer_limit:
                break
            pool = by_comp.get(cid, [])
            slug = f"composer-{genre_key(name) or cid[:8]}"
            if slug in used_ids:
                slug = f"{slug}-{cid[:6]}"
            used_ids.add(slug)
            candidates = [(math.log1p(t["listeners"]) + 1.0, t) for t in pool]
            tracks = curate_tracklist(
                candidates,
                size=40,
                min_size=25,
                key=slug,
                rotation_bucket=month,
                max_per_artist=15,
                distinct_titles=True,
                related=related,
            )
            if not tracks:
                continue
            g_slugs = top_genres(tracks, 4)
            items.append(EditorialItem(
                id=slug,
                name=f"Scored by {name}",
                description=trim_description(f"Signature scores, themes, and compositions by {name}."),
                archetype="producer",
                tier=1 if comp_count < 12 else 2,
                channels=channels_for_genres(g_slugs, 2) or ["soundtracks", "classical"],
                tracks=tracks,
                moods=["cinematic", "focus"],
                moments=["focus"],
                genres=g_slugs,
                era=era_bounds(tracks),
                cover_style="label",
                prefer_album_cover=True,
                rotation_kind="monthly",
            ))
            comp_count += 1

    return items


def movement_editions(
    con: duckdb.DuckDBPyConnection,
    today: date,
    related: Mapping[str, Mapping[str, float]] | None = None,
) -> list[EditorialItem]:
    has_areas = con.execute("SELECT count(*) FROM ed_artist_areas").fetchone()[0] > 0
    month = today.year * 12 + today.month
    items: list[EditorialItem] = []

    for idx, recipe in enumerate(MOVEMENTS):
        area_keys = [a.lower().strip() for a in recipe.areas]
        area_join = ""
        area_select = "0 AS area_hit"
        area_filter = ""
        if area_keys and has_areas:
            area_join = """
                LEFT JOIN (
                    SELECT DISTINCT artist, 1 AS area_hit
                    FROM ed_artist_areas
                    WHERE area_key IN (SELECT unnest($areas::VARCHAR[]))
                ) ah ON ah.artist = t.artist
            """
            area_select = "coalesce(ah.area_hit, 0) AS area_hit"
            area_filter = "AND coalesce(ah.area_hit, 0) = 1"

        params: dict[str, object] = {
            "genres": list(recipe.genres),
            "start_y": recipe.start_year,
            "end_y": recipe.end_year,
        }
        if area_keys and has_areas:
            params["areas"] = area_keys
        rows = con.execute(f"""
            WITH genre_hits AS (
                SELECT artist, count(*) AS g_hits
                FROM ed_artist_genre_keys
                WHERE slug IN (SELECT unnest($genres::VARCHAR[]))
                GROUP BY artist
            )
            SELECT {TRACK_SELECT}, gh.g_hits, {area_select}
            FROM editorial_tracks t
            JOIN genre_hits gh ON gh.artist = t.artist
            {area_join}
            WHERE t.is_studio AND NOT t.is_va AND NOT t.is_reissue
              AND t.year BETWEEN $start_y AND $end_y
              {area_filter}
            ORDER BY gh.g_hits DESC, t.listeners DESC, t.recording_id
            LIMIT 800
        """, params).fetchall()

        candidates = [
            (math.log1p(row[10] or 0) + 2.0 * min(int(row[11] or 0), 3), _row_to_track(row))
            for row in rows
        ]
        tracks = curate_tracklist(
            candidates,
            size=recipe.size,
            min_size=25,
            key=recipe.id,
            rotation_bucket=month,
            related=related,
        )
        if not tracks:
            continue
        items.append(EditorialItem(
            id=recipe.id,
            name=recipe.name,
            description=trim_description(recipe.description),
            archetype="movement",
            tier=1 if idx < 25 else 2,
            channels=list(recipe.channels),
            tracks=tracks,
            genres=top_genres(tracks),
            era=[recipe.start_year, recipe.end_year],
            region=recipe.areas[0] if recipe.areas else None,
            cover_style="era",
            prefer_album_cover=True,
            rotation_kind="monthly",
        ))
    return items


def women_editions(
    con: duckdb.DuckDBPyConnection,
    today: date,
    related: Mapping[str, Mapping[str, float]] | None = None,
) -> list[EditorialItem]:
    if not _table_exists(con, "ed_female_artists") or con.execute(
        "SELECT count(*) FROM ed_female_artists"
    ).fetchone()[0] == 0:
        return []
    month = today.year * 12 + today.month
    items: list[EditorialItem] = []
    for recipe in WOMEN_CHANNELS:
        rows = con.execute(f"""
            WITH genre_hits AS (
                SELECT artist, count(*) AS g_hits
                FROM ed_artist_genre_keys
                WHERE slug IN (SELECT unnest($genres::VARCHAR[]))
                GROUP BY artist
            )
            SELECT {TRACK_SELECT}, gh.g_hits
            FROM editorial_tracks t
            JOIN ed_female_artists fa ON fa.artist = t.artist
            JOIN genre_hits gh ON gh.artist = t.artist
            WHERE t.is_studio AND NOT t.is_va AND NOT t.is_reissue
            QUALIFY row_number() OVER (
                PARTITION BY t.artist
                ORDER BY t.listeners DESC, t.recording_id
            ) <= 5
            ORDER BY t.listeners DESC, gh.g_hits DESC, t.recording_id
            LIMIT 800
        """, {"genres": list(recipe.genres)}).fetchall()
        candidates = [
            (math.log1p(row[10] or 0) + 1.5 * min(int(row[11] or 0), 3), _row_to_track(row))
            for row in rows
        ]
        tracks = curate_tracklist(
            candidates,
            size=50,
            min_size=25,
            key=recipe.id,
            rotation_bucket=month,
            related=related,
        )
        if not tracks:
            continue
        items.append(EditorialItem(
            id=recipe.id,
            name=recipe.name,
            description=trim_description(recipe.description),
            archetype="voices",
            tier=1,
            channels=[recipe.channel],
            tracks=tracks,
            genres=top_genres(tracks),
            era=era_bounds(tracks),
            cover_style="essentials",
            prefer_album_cover=False,
            rotation_kind="monthly",
        ))
    return items


def craft_editions(
    con: duckdb.DuckDBPyConnection,
    today: date,
    related: Mapping[str, Mapping[str, float]] | None = None,
) -> list[EditorialItem]:
    month = today.year * 12 + today.month
    has_credits = _table_exists(con, "ed_credits") and con.execute("SELECT count(*) FROM ed_credits").fetchone()[0] > 0
    has_links = _table_exists(con, "ed_recording_links") and con.execute("SELECT count(*) FROM ed_recording_links").fetchone()[0] > 0
    has_tags = _table_exists(con, "ed_entity_tags") and con.execute("SELECT count(*) FROM ed_entity_tags").fetchone()[0] > 0
    items: list[EditorialItem] = []

    for recipe in CRAFT_RECIPES:
        rows: list[tuple] = []
        if recipe.mode == "instrument":
            if not has_credits:
                continue
            rows = con.execute(f"""
                SELECT {TRACK_SELECT}, ln(1 + t.listeners) + 1.0 AS score
                FROM (
                    SELECT DISTINCT recording
                    FROM ed_credits
                    WHERE role = 'instrument' AND lower(credit_name) IN (SELECT unnest($inst::VARCHAR[]))
                ) c
                JOIN editorial_tracks t ON t.recording = c.recording
                WHERE t.is_studio AND NOT t.is_va AND NOT t.is_reissue
                ORDER BY t.listeners DESC, t.recording_id
                LIMIT 800
            """, {"inst": [i.lower() for i in recipe.instruments]}).fetchall()
        elif recipe.mode == "soundtrack":
            params: dict[str, object] = {}
            ctes: list[str] = []
            match_unions: list[str] = []
            if recipe.genres:
                params["genres"] = list(recipe.genres)
                ctes.append("""
                    genre_artists AS (
                        SELECT DISTINCT artist
                        FROM ed_artist_genre_keys
                        WHERE slug IN (SELECT unnest($genres::VARCHAR[]))
                    )
                """)
                match_unions.append("""
                    SELECT t.recording
                    FROM editorial_tracks t
                    SEMI JOIN genre_artists ga ON ga.artist = t.artist
                    WHERE NOT t.is_reissue
                """)
            if has_tags and recipe.tags:
                params["tags"] = [t.lower() for t in recipe.tags]
                ctes.append("""
                    tag_entities AS (
                        SELECT DISTINCT kind, entity
                        FROM ed_entity_tags
                        WHERE tag IN (SELECT unnest($tags::VARCHAR[]))
                    )
                """)
                match_unions.extend([
                    """
                    SELECT t.recording
                    FROM editorial_tracks t
                    SEMI JOIN tag_entities te ON te.kind = 'recording' AND te.entity = t.recording
                    WHERE NOT t.is_reissue
                    """,
                    """
                    SELECT t.recording
                    FROM editorial_tracks t
                    SEMI JOIN tag_entities te ON te.kind = 'release_group' AND te.entity = t.album_id
                    WHERE NOT t.is_reissue
                    """,
                    """
                    SELECT t.recording
                    FROM editorial_tracks t
                    SEMI JOIN tag_entities te ON te.kind = 'artist' AND te.entity = t.artist
                    WHERE NOT t.is_reissue
                    """,
                ])
            if not match_unions:
                match_unions.append("SELECT t.recording FROM editorial_tracks t WHERE NOT t.is_reissue AND t.is_soundtrack")
            ctes.append(f"matched AS ({' UNION '.join(match_unions)})")
            rows = con.execute(f"""
                WITH {', '.join(ctes)}
                SELECT {TRACK_SELECT},
                       ln(1 + t.listeners) + (CASE WHEN t.is_soundtrack THEN 4.0 ELSE 0.0 END) AS score
                FROM editorial_tracks t
                SEMI JOIN matched m ON m.recording = t.recording
                WHERE NOT t.is_reissue
                ORDER BY score DESC, t.recording_id
                LIMIT 800
            """, params).fetchall()
        elif recipe.mode == "sampled":
            if not has_links:
                continue
            rows = con.execute(f"""
                SELECT {TRACK_SELECT},
                       ln(1 + l.score) * 5.0 + ln(1 + t.listeners) AS score
                FROM ed_recording_links l
                JOIN editorial_tracks t ON t.recording = l.recording
                WHERE l.kind = 'sampled' AND NOT t.is_va AND NOT t.is_reissue
                ORDER BY l.score DESC, t.listeners DESC, t.recording_id
                LIMIT 600
            """).fetchall()
        elif recipe.mode == "cover":
            if not has_links:
                continue
            rows = con.execute(f"""
                SELECT {TRACK_SELECT}, ln(1 + t.listeners) + 1.0 AS score
                FROM ed_recording_links l
                JOIN editorial_tracks t ON t.recording = l.recording
                WHERE l.kind = 'cover'
                  AND t.is_studio AND NOT t.is_va AND NOT t.is_reissue
                  AND EXISTS (
                      SELECT 1 FROM ed_artist_genre_keys gk
                      WHERE gk.artist = t.artist AND gk.slug IN (SELECT unnest($genres::VARCHAR[]))
                  )
                ORDER BY t.listeners DESC, t.recording_id
                LIMIT 600
            """, {"genres": list(recipe.genres)}).fetchall()
        elif recipe.mode == "live":
            rows = con.execute(f"""
                SELECT {TRACK_SELECT}, ln(1 + t.listeners) + 1.0 AS score
                FROM editorial_tracks t
                WHERE t.is_live AND NOT t.is_va AND NOT t.is_reissue
                  AND EXISTS (
                      SELECT 1 FROM ed_artist_genre_keys gk
                      WHERE gk.artist = t.artist AND gk.slug IN (SELECT unnest($genres::VARCHAR[]))
                  )
                ORDER BY t.listeners DESC, t.recording_id
                LIMIT 600
            """, {"genres": list(recipe.genres)}).fetchall()
        elif recipe.mode == "duration":
            dur_clauses = ["t.duration_ms IS NOT NULL"]
            if recipe.min_duration_ms is not None:
                dur_clauses.append(f"t.duration_ms >= {int(recipe.min_duration_ms)}")
            if recipe.max_duration_ms is not None:
                dur_clauses.append(f"t.duration_ms <= {int(recipe.max_duration_ms)}")
            rows = con.execute(f"""
                SELECT {TRACK_SELECT}, ln(1 + t.listeners) + 1.0 AS score
                FROM editorial_tracks t
                WHERE t.is_studio AND NOT t.is_va AND NOT t.is_reissue
                  AND {' AND '.join(dur_clauses)}
                  AND EXISTS (
                      SELECT 1 FROM ed_artist_genre_keys gk
                      WHERE gk.artist = t.artist AND gk.slug IN (SELECT unnest($genres::VARCHAR[]))
                  )
                ORDER BY t.listeners DESC, t.recording_id
                LIMIT 600
            """, {"genres": list(recipe.genres)}).fetchall()

        candidates = [(float(row[11] or 0.0), _row_to_track(row)) for row in rows]
        tracks = curate_tracklist(
            candidates,
            size=recipe.size,
            min_size=25,
            key=recipe.id,
            rotation_bucket=month,
            max_per_artist=recipe.max_per_artist,
            distinct_titles=recipe.mode == "cover",
            related=related,
        )
        if not tracks:
            continue
        tier = 1 if recipe.mode in ("instrument", "soundtrack", "sampled") else 2
        items.append(EditorialItem(
            id=recipe.id,
            name=recipe.name,
            description=trim_description(recipe.description),
            archetype="craft",
            tier=tier,
            channels=list(recipe.channels),
            tracks=tracks,
            moods=list(recipe.moods),
            moments=list(recipe.moments),
            genres=top_genres(tracks),
            era=era_bounds(tracks),
            cover_style="scene",
            prefer_album_cover=True,
            rotation_kind="monthly",
        ))
    return items


def pulse_editions(
    con: duckdb.DuckDBPyConnection,
    today: date,
    recent_folder: Path,
    excluded: set[str],
    related: Mapping[str, Mapping[str, float]] | None = None,
) -> list[EditorialItem]:
    weekly_audience(con, recent_folder, today)
    cutoff = friday(today)
    cursor = con.execute(f"""
        WITH candidates AS (
            SELECT r.recording FROM recordings r JOIN summaries s ON s.rg = r.rg
            WHERE s.firstReleaseDate BETWEEN $start AND $cutoff AND len(s.firstReleaseDate) = 10
              AND s.type IN ('Album', 'EP', 'Single') AND len(s.secondaryTypes) = 0 AND r.official
            UNION SELECT recording FROM audience
        ), originals AS (
            SELECT r.recording, r.artist, r.title, r.durationMs, s.rg, s.title AS album, s.cover,
                   s.firstReleaseDate AS released, s.type = 'Single' AS single, {song_key("r.title")} AS song
            FROM candidates JOIN recordings r USING (recording) JOIN summaries s ON s.rg = r.rg
            WHERE r.official AND NOT s.bootlegOnly AND s.firstReleaseDate <= $today
              AND length(trim(r.title)) > 0 AND length(trim(s.title)) > 0
              AND NOT regexp_matches(r.title, $noise, 'i')
              AND (r.durationMs IS NULL OR r.durationMs >= 60000)
              AND s.type IN ('Album', 'EP', 'Single') AND len(s.secondaryTypes) = 0
              AND r.artist NOT IN (SELECT unnest($excluded::UUID[]))
            QUALIFY row_number() OVER (PARTITION BY r.recording ORDER BY s.firstReleaseDate, r.rg) = 1
        ), prior_songs AS (
            SELECT DISTINCT r.artist, {song_key("r.title")} AS song
            FROM recordings r JOIN summaries s ON s.rg = r.rg
            WHERE r.artist IN (SELECT DISTINCT artist FROM originals WHERE released BETWEEN $start AND $cutoff)
              AND r.official AND NOT s.bootlegOnly AND s.firstReleaseDate < $prior_cutoff
              AND length(s.firstReleaseDate) >= 4
        ), stats AS (
            SELECT o.*, coalesce(w.current_week, 0) AS plays, coalesce(w.prior_week, 0) AS previous,
                   coalesce(a.listeners, 0) AS reach, coalesce(t.listeners, 0) AS listeners,
                   (ps.artist IS NOT NULL) AS older_song
            FROM originals o LEFT JOIN audience w USING (recording)
            LEFT JOIN artist_stats a USING (artist) LEFT JOIN recording_stats t USING (recording)
            LEFT JOIN prior_songs ps ON ps.artist = o.artist AND ps.song = o.song
        ), scored AS (
            SELECT *, 'fresh' AS kind,
                   ((try_cast(released AS DATE) - $first_date) // 7) * 12
                   + ln(1 + plays) * 4 + ln(1 + listeners) + ln(1 + reach) + 2 * single::INT AS score
            FROM stats WHERE released BETWEEN $start AND $cutoff AND len(released) = 10
              AND try_cast(released AS DATE) IS NOT NULL AND NOT older_song
              AND NOT regexp_matches(title, $reissue, 'i')
              AND NOT regexp_matches(album, $reissue, 'i')
              AND (reach >= 30 OR listeners >= 5 OR plays >= 5)
            UNION ALL
            SELECT *, 'now' AS kind, plays + greatest(0, plays - previous) AS score
            FROM stats WHERE plays >= 5
            UNION ALL
            SELECT *, 'rising' AS kind, (plays - previous) / sqrt(previous + 5) AS score
            FROM stats WHERE plays >= 5 AND plays - previous >= 3 AND plays >= 1.25 * previous AND reach < 10000
        ), leads AS (
            SELECT * FROM scored
            QUALIFY row_number() OVER (PARTITION BY artist, kind ORDER BY score DESC, recording) = 1
        )
        SELECT kind, score,
               recording::VARCHAR, leads.artist::VARCHAR, c.name, coalesce(g.genres, c.genres, []),
               title, durationMs, rg::VARCHAR, album, cover, try_cast(left(released, 4) AS INT),
               shown(listeners)
        FROM leads
        JOIN core c ON c.id = leads.artist
        LEFT JOIN ed_clean_genres g ON g.artist = leads.artist
        WHERE length(trim(c.name)) > 0
        ORDER BY score DESC, recording
    """, {
        "start": (cutoff - timedelta(days=27)).isoformat(),
        "cutoff": cutoff.isoformat(),
        "prior_cutoff": (cutoff - timedelta(days=365)).isoformat(),
        "today": today.isoformat(),
        "first_date": cutoff - timedelta(days=27),
        "noise": NOISE_TITLE_PATTERN,
        "reissue": REISSUE_TITLE_PATTERN,
        "excluded": sorted(excluded),
    })

    channel_genres = {ch.key: set(ch.genres) for ch in CHANNELS}
    buckets: dict[tuple[str, str], list[tuple[float, dict]]] = defaultdict(list)
    while batch := cursor.fetchmany(1000):
        for row in batch:
            kind = row[0]
            score = float(row[1])
            track = _row_to_track(row[2:13])
            g_keys = {genre_key(g) for g in track["genres"]}
            if len(buckets[kind, ""]) < 160:
                buckets[kind, ""].append((score, track))
            for ch_key, ch_set in channel_genres.items():
                if g_keys & ch_set and len(buckets[kind, ch_key]) < 120:
                    buckets[kind, ch_key].append((score, track))

    items: list[EditorialItem] = []
    seen_per_scope: dict[str, list[set[str]]] = defaultdict(list)
    global_meta = {
        "fresh": ("pulse-fresh", "Radar Weekly", "Brand-new releases worth hearing this week.", 50, "weekly"),
        "now": ("pulse-now", "Aurral Now", "What listeners are spinning most right now.", 50, "daily"),
        "rising": ("pulse-rising", "Under the Radar", "Breakout tracks gaining momentum this week.", 50, "weekly"),
    }
    for kind, (pid, name, desc, size, rot) in global_meta.items():
        ranked = list(buckets.get((kind, ""), ()))
        if kind == "rising" and ranked:
            headliners = set().union(*seen_per_scope[""]) if seen_per_scope[""] else set()
            ranked = [(s - (1000.0 if t["recordingId"] in headliners else 0.0), t) for s, t in ranked]
        tracks = curate_tracklist(
            ranked,
            size=size,
            min_size=25,
            key=pid,
            rotation_bucket=0,
            shape_popularity=False,
            related=related,
            opener_rotation=today.toordinal() if kind == "now" else friday(today).toordinal() // 7,
        )
        if not tracks:
            continue
        ids = {t["recordingId"] for t in tracks}
        if any(len(ids & prev) > len(tracks) * 0.70 for prev in seen_per_scope[""]):
            continue
        seen_per_scope[""].append(ids)
        items.append(EditorialItem(
            id=pid,
            name=name,
            description=desc,
            archetype=kind,
            tier=1,
            channels=[],
            tracks=tracks,
            genres=top_genres(tracks),
            era=era_bounds(tracks),
            cover_style="chart",
            prefer_album_cover=True,
            rotation_kind=rot,
        ))

    for ch in CHANNELS:
        specs = (
            ("fresh", f"pulse-fresh-{ch.key}", ch.fresh_name, f"New {ch.name.lower()} releases from the past few weeks.", "weekly"),
            ("now", f"pulse-now-{ch.key}", ch.now_name, f"Most played {ch.name.lower()} tracks right now.", "daily"),
            ("rising", f"pulse-rising-{ch.key}", ch.rising_name, f"Fast-rising {ch.name.lower()} tracks catching ears.", "weekly"),
        )
        for kind, pid, name, desc, rot in specs:
            ranked = list(buckets.get((kind, ch.key), ()))
            if kind == "rising" and ranked and seen_per_scope[ch.key]:
                headliners = set().union(*seen_per_scope[ch.key])
                ranked = [(s - (1000.0 if t["recordingId"] in headliners else 0.0), t) for s, t in ranked]
            tracks = curate_tracklist(
                ranked,
                size=40,
                min_size=25,
                key=pid,
                rotation_bucket=0,
                shape_popularity=False,
                related=related,
                opener_rotation=today.toordinal() if kind == "now" else friday(today).toordinal() // 7,
            )
            if not tracks:
                continue
            ids = {t["recordingId"] for t in tracks}
            if any(len(ids & prev) > len(tracks) * 0.70 for prev in seen_per_scope[ch.key]):
                continue
            seen_per_scope[ch.key].append(ids)
            items.append(EditorialItem(
                id=pid,
                name=name,
                description=trim_description(desc),
                archetype=kind,
                tier=1,
                channels=[ch.key],
                tracks=tracks,
                genres=top_genres(tracks),
                era=era_bounds(tracks),
                cover_style="chart",
                prefer_album_cover=True,
                rotation_kind=rot,
            ))

    target_year = today.year if today.month == 12 else today.year - 1
    year_rows = con.execute(f"""
        SELECT {TRACK_SELECT}
        FROM editorial_tracks t
        WHERE t.is_studio AND NOT t.is_va AND NOT t.is_reissue
          AND t.year = ?
        ORDER BY t.listeners DESC, t.recording_id
        LIMIT 2500
    """, [target_year]).fetchall()
    year_tracks = [_row_to_track(r) for r in year_rows]
    if year_tracks:
        global_year = curate_tracklist(
            [(math.log1p(t["listeners"]) + 1.0, t) for t in year_tracks],
            size=50,
            min_size=25,
            key=f"best-{target_year}",
            rotation_bucket=target_year,
            shape_popularity=False,
            related=related,
        )
        if global_year:
            items.append(EditorialItem(
                id=f"best-{target_year}",
                name=f"Best of {target_year}",
                description=f"Standout tracks that defined {target_year}.",
                archetype="year",
                tier=1,
                channels=[],
                tracks=global_year,
                genres=top_genres(global_year),
                era=[target_year, target_year],
                year=target_year,
                cover_style="chart",
                prefer_album_cover=True,
                rotation_kind="final" if target_year < today.year else "monthly",
            ))
        for ch_key in TOP_YEAR_CHANNELS:
            ch = next((c for c in CHANNELS if c.key == ch_key), None)
            if not ch:
                continue
            ch_set = set(ch.genres)
            ch_pool = [
                (math.log1p(t["listeners"]) + 1.0, t)
                for t in year_tracks
                if {genre_key(g) for g in t["genres"]} & ch_set
            ]
            ch_tracks = curate_tracklist(
                ch_pool,
                size=40,
                min_size=25,
                key=f"best-{target_year}-{ch.key}",
                rotation_bucket=target_year,
                shape_popularity=False,
                related=related,
            )
            if ch_tracks:
                items.append(EditorialItem(
                    id=f"best-{target_year}-{ch.key}",
                    name=f"Best of {target_year}: {ch.name}",
                    description=trim_description(f"Defining {ch.name.lower()} songs from {target_year}."),
                    archetype="year",
                    tier=2,
                    channels=[ch.key],
                    tracks=ch_tracks,
                    genres=top_genres(ch_tracks),
                    era=[target_year, target_year],
                    year=target_year,
                    cover_style="chart",
                    prefer_album_cover=True,
                    rotation_kind="final" if target_year < today.year else "monthly",
                ))
    return items


def reference_editions(
    pools: dict[str, Genre],
    today: date,
    related: Mapping[str, Mapping[str, float]] | None = None,
    max_genres: int = 140,
) -> list[EditorialItem]:
    if not pools:
        return []
    month = today.year * 12 + today.month
    core_keys = {g for ch in CHANNELS for g in ch.genres[:3]}
    ranked_keys = sorted(
        pools,
        key=lambda k: (
            k not in core_keys,
            -sum(a.get("listeners", 0) for a in pools[k].artists),
            k,
        ),
    )[:max_genres]

    items: list[EditorialItem] = []
    for key in ranked_keys:
        genre = pools[key]
        ch = channels_for_genres([key], 2) or ["indie-alternative"]
        all_tracks = [
            {
                "artistId": artist["id"],
                "artistName": artist["name"],
                "genres": artist["genres"],
                "recordingId": track["recordingId"],
                "title": track["title"],
                "durationMs": track.get("durationMs"),
                "albumId": track["albumId"],
                "albumTitle": track["albumTitle"],
                "cover": track.get("cover"),
                "year": track.get("year"),
                "listeners": int(track.get("listeners") or artist.get("listeners") or 0),
                "_rank": rank,
                "_track_idx": idx,
            }
            for rank, artist in enumerate(genre.artists)
            for idx, track in enumerate(artist["tracks"])
        ]

        ess_cands = [
            (math.log1p(t["listeners"]) + max(0.0, 20.0 - t["_rank"] * 0.2), {k: v for k, v in t.items() if not k.startswith("_")})
            for t in all_tracks
            if t["_track_idx"] < 2
        ]
        ess = curate_tracklist(
            ess_cands,
            size=45,
            min_size=30,
            key=f"ref-essentials-{key}",
            rotation_bucket=month,
            related=related,
        )
        if ess:
            lead = _featured_artists(ess, 3)
            items.append(EditorialItem(
                id=f"ref-essentials-{key}",
                name=f"{genre.name} Essentials",
                description=fit_artist_description(f"Defining {genre.name.lower()} tracks from", lead),
                archetype="essentials",
                tier=3,
                channels=ch,
                tracks=ess,
                genres=[key],
                era=era_bounds(ess),
                cover_style="essentials",
                prefer_album_cover=False,
                rotation_kind="monthly",
            ))

        deep_cands = [
            (math.log1p(t["listeners"]) + (1.0 / (1.0 + t["_rank"] / 40.0)), {k: v for k, v in t.items() if not k.startswith("_")})
            for t in all_tracks
            if t["_track_idx"] >= 2
        ]
        deep = curate_tracklist(
            deep_cands,
            size=40,
            min_size=30,
            key=f"ref-deep-cuts-{key}",
            rotation_bucket=month,
            shape_popularity=False,
            related=related,
        )
        if deep:
            items.append(EditorialItem(
                id=f"ref-deep-cuts-{key}",
                name=f"{genre.name} Deep Cuts",
                description=trim_description(f"Deeper cuts and cult favorites from the {genre.name.lower()} catalog."),
                archetype="deep-cuts",
                tier=3,
                channels=ch,
                tracks=deep,
                genres=[key],
                era=era_bounds(deep),
                cover_style="essentials",
                prefer_album_cover=True,
                rotation_kind="monthly",
            ))

        decades = sorted({(t["year"] // 10) * 10 for t in all_tracks if isinstance(t["year"], int) and 1950 <= t["year"] <= today.year})
        for decade in decades:
            dec_cands = [
                (math.log1p(t["listeners"]) + max(0.0, 15.0 - t["_rank"] * 0.15), {k: v for k, v in t.items() if not k.startswith("_")})
                for t in all_tracks
                if isinstance(t["year"], int) and decade <= t["year"] < decade + 10
            ]
            dec_tracks = curate_tracklist(
                dec_cands,
                size=40,
                min_size=30,
                key=f"ref-{decade}s-{key}",
                rotation_bucket=month,
                related=related,
            )
            if not dec_tracks:
                continue
            label = str(decade) if decade >= 2000 else str(decade)[2:]
            lead = _featured_artists(dec_tracks, 3)
            items.append(EditorialItem(
                id=f"ref-{decade}s-{key}",
                name=f"{label}s {genre.name}",
                description=fit_artist_description(f"Essential {label}s {genre.name.lower()} by", lead),
                archetype="decade",
                tier=3,
                channels=ch,
                tracks=dec_tracks,
                genres=[key],
                era=[decade, min(decade + 9, today.year)],
                decade=decade,
                cover_style="era",
                prefer_album_cover=True,
                rotation_kind="monthly",
            ))
    return items
