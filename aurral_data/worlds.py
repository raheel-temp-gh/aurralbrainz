import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import date
from pathlib import Path

import duckdb

from acoustic import audio_distance
from editorial import friday
from editorial_generators import (
    EditorialItem,
    TRACK_SELECT,
    _featured_artists,
    _row_to_track,
    _table_exists,
    era_bounds,
    fit_artist_description,
    top_genres,
    trim_description,
)
from editorial_recipes import CHANNEL_BY_KEY, channels_for_genres
from editorial_tracks import curate_tracklist
from genres import genre_key

CATALOG_PATH = Path(__file__).resolve().parent / "worlds_catalog.json"
DEFAULT_RESOLUTIONS = (1.0, 2.2)
MAX_NEIGHBORS_PER_NODE = 25
MIN_EDGE_WEIGHT = 0.05
MIN_COHESION = 0.25
JACCARD_MATCH_THRESHOLD = 0.35
DEDUP_JACCARD_THRESHOLD = 0.45
ARTIST_DEDUP_JACCARD_THRESHOLD = 0.45

MOOD_TAG_MAP = {
    "chill": ("chill", "Chill"),
    "mellow": ("chill", "Mellow"),
    "relaxing": ("chill", "Laid-Back"),
    "dreamy": ("dreamy", "Dreamy"),
    "ethereal": ("dreamy", "Ethereal"),
    "atmospheric": ("atmospheric", "Atmospheric"),
    "dark": ("dark", "After Dark"),
    "brooding": ("dark", "Nocturnal"),
    "melancholic": ("melancholic", "Melancholy"),
    "melancholy": ("melancholic", "Melancholy"),
    "sad": ("sad", "Bittersweet"),
    "upbeat": ("upbeat", "Upbeat"),
    "happy": ("feel-good", "Sunlit"),
    "feel good": ("feel-good", "Feel-Good"),
    "energetic": ("energetic", "High-Voltage"),
    "aggressive": ("aggressive", "Raw"),
    "hypnotic": ("hypnotic", "Hypnotic"),
    "warm": ("warm", "Warm"),
    "romantic": ("romantic", "Velvet"),
    "acoustic": ("acoustic", "Acoustic"),
    "ambient": ("calm", "Floating"),
    "nocturnal": ("nocturnal", "Midnight"),
    "late night": ("nocturnal", "Late Night"),
    "lo-fi": ("chill", "Hazy"),
}
FALLBACK_FRAMES = (
    "{genre} Underground",
    "{genre} Orbit",
    "{genre} Sessions",
    "{genre} Afterhours",
    "Deep {genre}",
    "{genre} Club",
)


def _normalize_graph(
    related: Mapping[str, Mapping[str, float]],
    allowed: set[str],
    audio: Mapping[str, tuple[float, ...]] | None = None,
    min_weight: float = MIN_EDGE_WEIGHT,
    max_neighbors: int = MAX_NEIGHBORS_PER_NODE,
) -> tuple[list[str], list[list[tuple[int, float]]]]:
    sym: dict[str, dict[str, float]] = defaultdict(dict)
    for src, nbrs in related.items():
        if src not in allowed:
            continue
        v_src = audio.get(src) if audio else None
        for dst, raw in nbrs.items():
            if dst == src or dst not in allowed:
                continue
            w = float(raw)
            if w < min_weight:
                continue
            if v_src is not None and audio is not None:
                v_dst = audio.get(dst)
                if v_dst is not None:
                    w *= max(0.25, 1.0 - 0.65 * audio_distance(v_src, v_dst))
            prev = sym[src].get(dst)
            val = w if prev is None else 0.5 * (prev + w)
            sym[src][dst] = val
            sym[dst][src] = val

    if not sym:
        return [], []

    deg = {u: sum(nbrs.values()) for u, nbrs in sym.items()}
    trimmed: dict[str, dict[str, float]] = defaultdict(dict)
    for u, nbrs in sym.items():
        du = deg[u]
        if du <= 0:
            continue
        normed = [
            (v, w / math.sqrt(du * deg[v]))
            for v, w in nbrs.items()
            if deg.get(v, 0.0) > 0
        ]
        normed.sort(key=lambda pair: (-pair[1], pair[0]))
        for v, nw in normed[:max_neighbors]:
            if nw > 0:
                trimmed[u][v] = max(trimmed[u].get(v, 0.0), nw)
                trimmed[v][u] = max(trimmed[v].get(u, 0.0), nw)

    nodes = sorted(trimmed)
    idx = {u: i for i, u in enumerate(nodes)}
    adj: list[list[tuple[int, float]]] = [[] for _ in nodes]
    for u, nbrs in trimmed.items():
        ui = idx[u]
        adj[ui] = sorted((idx[v], w) for v, w in nbrs.items())
    return nodes, adj


def louvain_communities(
    adj: list[list[tuple[int, float]]],
    *,
    resolution: float = 1.0,
    max_passes: int = 20,
    max_levels: int = 8,
) -> list[int]:
    n_orig = len(adj)
    if n_orig == 0:
        return []

    node_to_super = list(range(n_orig))
    cur_adj = adj
    self_loops = [0.0] * n_orig

    for _ in range(max_levels):
        n = len(cur_adj)
        degrees = [self_loops[i] + sum(w for _, w in cur_adj[i]) for i in range(n)]
        m2 = sum(degrees)
        if m2 <= 0.0:
            break

        comm = list(range(n))
        tot = list(degrees)
        improved_any = False

        for _ in range(max_passes):
            moved = False
            for i in range(n):
                ki = degrees[i]
                if ki <= 0.0:
                    continue
                old_c = comm[i]
                tot[old_c] -= ki

                neigh_weights: dict[int, float] = {}
                for j, w in cur_adj[i]:
                    cj = comm[j]
                    neigh_weights[cj] = neigh_weights.get(cj, 0.0) + w
                if old_c not in neigh_weights:
                    neigh_weights[old_c] = 0.0

                inv_m2 = resolution * ki / m2
                old_gain = neigh_weights[old_c] - tot[old_c] * inv_m2
                best_c = old_c
                best_gain = old_gain

                for c, kin in neigh_weights.items():
                    gain = kin - tot[c] * inv_m2
                    if gain > best_gain + 1e-12 or (abs(gain - best_gain) <= 1e-12 and c < best_c and gain > old_gain + 1e-12):
                        best_gain = gain
                        best_c = c

                comm[i] = best_c
                tot[best_c] += ki
                if best_c != old_c:
                    moved = True
                    improved_any = True
            if not moved:
                break

        if not improved_any:
            break

        remap: dict[int, int] = {}
        new_comm = [0] * n
        for i, c in enumerate(comm):
            if c not in remap:
                remap[c] = len(remap)
            new_comm[i] = remap[c]

        for orig_i in range(n_orig):
            node_to_super[orig_i] = new_comm[node_to_super[orig_i]]

        num_super = len(remap)
        if num_super == n:
            break

        next_edges: list[dict[int, float]] = [defaultdict(float) for _ in range(num_super)]
        next_loops = [0.0] * num_super
        for i in range(n):
            ci = new_comm[i]
            next_loops[ci] += self_loops[i]
            for j, w in cur_adj[i]:
                cj = new_comm[j]
                if ci == cj:
                    next_loops[ci] += w
                else:
                    next_edges[ci][cj] += w

        cur_adj = [sorted(ed.items()) for ed in next_edges]
        self_loops = next_loops

    return node_to_super


def _read_catalog_file(path: Path | None) -> list[dict]:
    if path is None or not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    worlds = data.get("worlds") if isinstance(data, dict) else None
    return [w for w in worlds if isinstance(w, dict) and w.get("id") and w.get("name")] if isinstance(worlds, list) else []


def load_worlds_catalog(path: Path = CATALOG_PATH) -> list[dict]:
    return _read_catalog_file(path)


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _stable_world_id(core_ids: list[str]) -> str:
    digest = hashlib.blake2s(",".join(sorted(core_ids[:10])).encode(), digest_size=5).hexdigest()
    return f"world-{digest}"


def _fallback_metadata(
    cluster_tracks: list[dict],
    global_genre_freq: Mapping[str, float],
    total_tracks: int,
    artist_areas: Mapping[str, list[str]],
    entity_tags: Mapping[str, Counter[str]],
    used_names: set[str],
    stable_id: str,
) -> tuple[str, str, list[str], list[str], list[str], str | None]:
    raw_genre_counts: Counter[str] = Counter()
    slug_to_display: dict[str, Counter[str]] = defaultdict(Counter)
    for t in cluster_tracks:
        for g in t.get("genres") or []:
            slug = genre_key(g)
            if slug:
                raw_genre_counts[slug] += 1
                slug_to_display[slug][g] += 1

    distinctive: list[tuple[float, str]] = []
    n_tracks = max(1, len(cluster_tracks))
    for slug, cnt in raw_genre_counts.items():
        if cnt < max(3, n_tracks * 0.08):
            continue
        local_share = cnt / n_tracks
        global_share = global_genre_freq.get(slug, 1.0 / max(1, total_tracks))
        lift = local_share * math.log1p(local_share / max(global_share, 1e-5))
        distinctive.append((lift, slug))
    distinctive.sort(key=lambda pair: (-pair[0], pair[1]))

    top_slugs = [slug for _, slug in distinctive[:4]] or top_genres(cluster_tracks, 4)
    primary_slug = top_slugs[0] if top_slugs else "eclectic"
    primary_name = (
        slug_to_display[primary_slug].most_common(1)[0][0]
        if primary_slug in slug_to_display
        else primary_slug.replace("-", " ").title()
    )
    channels = channels_for_genres(top_slugs or top_genres(cluster_tracks, 6), 2) or ["indie-alternative"]

    area_counts: Counter[str] = Counter()
    seen_artists: set[str] = set()
    for t in cluster_tracks:
        aid = t["artistId"]
        if aid in seen_artists:
            continue
        seen_artists.add(aid)
        for area in artist_areas.get(aid, ()):
            area_counts[area] += 1
    dominant_region: str | None = None
    if area_counts and seen_artists:
        top_area, area_cnt = area_counts.most_common(1)[0]
        if area_cnt / len(seen_artists) >= 0.45 and top_area.lower() not in ("united states", "united kingdom"):
            dominant_region = top_area

    tag_scores: Counter[str] = Counter()
    for t in cluster_tracks:
        for key in (t["recordingId"], t["albumId"], t["artistId"]):
            if key in entity_tags:
                tag_scores.update(entity_tags[key])
    moods: list[str] = []
    mood_adj: str | None = None
    for tag, _ in tag_scores.most_common(10):
        mapped = MOOD_TAG_MAP.get(tag.lower())
        if mapped:
            m_key, adj = mapped
            if m_key not in moods:
                moods.append(m_key)
            if mood_adj is None:
                mood_adj = adj
            if len(moods) == 2:
                break

    era = era_bounds(cluster_tracks)
    era_prefix: str | None = None
    if era and (era[1] - era[0]) <= 12 and era[0] >= 1960:
        dec = (era[0] // 10) * 10
        era_prefix = f"{dec}s" if dec >= 2000 else f"{str(dec)[2:]}s"

    candidates: list[str] = []
    if dominant_region:
        candidates.append(f"{dominant_region} {primary_name}")
    if mood_adj and mood_adj.lower() not in primary_name.lower():
        candidates.append(f"{mood_adj} {primary_name}")
    if era_prefix:
        candidates.append(f"{era_prefix} {primary_name} Scene")
    frame_idx = int(hashlib.blake2s(stable_id.encode(), digest_size=2).hexdigest(), 16) % len(FALLBACK_FRAMES)
    for offset in range(len(FALLBACK_FRAMES)):
        frame = FALLBACK_FRAMES[(frame_idx + offset) % len(FALLBACK_FRAMES)]
        candidates.append(frame.format(genre=primary_name))

    chosen_name = candidates[0]
    for cand in candidates:
        clean_cand = cand[:32].strip()
        if clean_cand.casefold() not in used_names:
            chosen_name = clean_cand
            break
    else:
        lead = _featured_artists(cluster_tracks, 1)
        chosen_name = f"{primary_name}: {lead[0]}"[:32].strip() if lead else f"{primary_name} ({stable_id[-4:]})"

    used_names.add(chosen_name.casefold())
    leads = _featured_artists(cluster_tracks, 3)
    desc = fit_artist_description(f"{primary_name} scene featuring", leads)
    moments = ["late-night"] if any(m in ("dark", "nocturnal", "dreamy") for m in moods) else []
    return chosen_name, desc, channels, moods, moments, dominant_region


def world_editions(
    con: duckdb.DuckDBPyConnection,
    today: date,
    related: Mapping[str, Mapping[str, float]],
    *,
    audio: Mapping[str, tuple[float, ...]] | None = None,
    catalog_path: Path = CATALOG_PATH,
    evidence_path: Path | None = None,
    resolutions: tuple[float, ...] = DEFAULT_RESOLUTIONS,
    min_tracks: int = 45,
    min_artists: int = 35,
    max_worlds: int = 400,
    max_nodes: int = 80_000,
) -> list[EditorialItem]:
    if not related:
        return []
    rows = con.execute(f"""
        SELECT {TRACK_SELECT}
        FROM editorial_tracks t
        WHERE t.is_studio AND NOT t.is_va AND NOT t.is_reissue
        ORDER BY t.listeners DESC, t.recording_id
        LIMIT ?
    """, [max_nodes]).fetchall()
    if not rows:
        return []

    track_by_id: dict[str, dict] = {}
    global_genre_counts: Counter[str] = Counter()
    for row in rows:
        t = _row_to_track(row)
        track_by_id[t["recordingId"]] = t
        for g in t["genres"]:
            slug = genre_key(g)
            if slug:
                global_genre_counts[slug] += 1
    total_tracks = len(track_by_id)
    global_genre_freq = {g: c / total_tracks for g, c in global_genre_counts.items()}

    nodes, adj = _normalize_graph(related, set(track_by_id), audio=audio)
    if len(nodes) < min_tracks:
        return []

    artist_areas: dict[str, list[str]] = defaultdict(list)
    if _table_exists(con, "ed_artist_meta"):
        for aid, begin_area, area in con.execute(
            "SELECT artist::VARCHAR, begin_area_name, area_name FROM ed_artist_meta"
        ).fetchall():
            if begin_area:
                artist_areas[aid].append(begin_area)
            elif area:
                artist_areas[aid].append(area)

    entity_tags: dict[str, Counter[str]] = defaultdict(Counter)
    if _table_exists(con, "ed_entity_tags"):
        for entity, tag, cnt in con.execute(
            "SELECT entity::VARCHAR, lower(tag), count FROM ed_entity_tags WHERE count >= 2"
        ).fetchall():
            if tag in MOOD_TAG_MAP:
                entity_tags[entity][tag] += int(cnt)

    discovered: list[dict] = []
    for res in resolutions:
        labels = louvain_communities(adj, resolution=res)
        members_by_comm: dict[int, list[int]] = defaultdict(list)
        for node_i, comm_id in enumerate(labels):
            members_by_comm[comm_id].append(node_i)

        for comm_nodes in members_by_comm.values():
            if len(comm_nodes) < min_tracks:
                continue
            member_set = set(comm_nodes)
            artist_ids = {track_by_id[nodes[i]]["artistId"] for i in comm_nodes}
            if len(artist_ids) < min_artists:
                continue

            internal_w = 0.0
            total_w = 0.0
            node_scores: list[tuple[float, str]] = []
            for i in comm_nodes:
                in_w = 0.0
                deg_w = 0.0
                for j, w in adj[i]:
                    deg_w += w
                    if j in member_set:
                        in_w += w
                internal_w += in_w
                total_w += deg_w
                rid = nodes[i]
                track = track_by_id[rid]
                centrality = (in_w / max(deg_w, 1e-6)) * math.log1p(in_w * 10.0)
                score = centrality * (1.0 + 0.35 * math.log1p(track["listeners"]))
                node_scores.append((score, rid))

            cohesion = internal_w / max(total_w, 1e-6)
            if cohesion < MIN_COHESION:
                continue
            node_scores.sort(key=lambda pair: (-pair[0], pair[1]))
            core_ids = [rid for _, rid in node_scores[:30]]
            core_artist_names: list[str] = []
            seen_core_artists: set[str] = set()
            for _, rid in node_scores:
                aname = (track_by_id[rid].get("artistName") or "").strip().casefold()
                if aname and aname not in seen_core_artists:
                    seen_core_artists.add(aname)
                    core_artist_names.append(aname)
                    if len(core_artist_names) >= 15:
                        break
            total_listeners = sum(track_by_id[rid]["listeners"] for _, rid in node_scores)
            quality = cohesion * math.log1p(total_listeners) * math.log1p(len(artist_ids))
            discovered.append({
                "resolution": res,
                "cohesion": cohesion,
                "quality": quality,
                "core_ids": core_ids,
                "core_set": set(core_ids),
                "core_artists": set(core_artist_names),
                "node_scores": node_scores,
                "artist_count": len(artist_ids),
            })

    discovered.sort(key=lambda c: (-c["quality"], c["core_ids"][0]))

    kept: list[dict] = []
    for cand in discovered:
        if any(
            _jaccard(cand["core_set"], prev["core_set"]) >= DEDUP_JACCARD_THRESHOLD
            or _jaccard(cand["core_artists"], prev["core_artists"]) >= ARTIST_DEDUP_JACCARD_THRESHOLD
            for prev in kept
        ):
            continue
        kept.append(cand)
        if len(kept) >= max_worlds:
            break

    catalog_entries = load_worlds_catalog(catalog_path)
    catalog_sets = [
        (
            entry,
            set(entry.get("coreIds") or ()),
            {str(a).strip().casefold() for a in entry.get("topArtists") or () if str(a).strip()},
        )
        for entry in catalog_entries
    ]
    matched_catalog: set[str] = set()
    used_names: set[str] = {entry["name"].casefold() for entry in catalog_entries}
    used_ids: set[str] = set()
    evidence_records: list[dict] = []
    week = friday(today).toordinal() // 7
    items: list[EditorialItem] = []

    for rank_idx, cluster in enumerate(kept):
        best_entry = None
        best_sim = 0.0
        for entry, cset, aset in catalog_sets:
            if entry["id"] in matched_catalog:
                continue
            sim = _jaccard(cluster["core_set"], cset)
            if aset:
                sim = max(sim, _jaccard(cluster["core_artists"], aset))
            if sim >= JACCARD_MATCH_THRESHOLD and sim > best_sim:
                best_sim = sim
                best_entry = entry

        size = 50 if len(cluster["node_scores"]) >= 70 else 45
        candidates = [(score, track_by_id[rid]) for score, rid in cluster["node_scores"]]
        stable_id = best_entry["id"] if best_entry else _stable_world_id(cluster["core_ids"])
        if stable_id in used_ids:
            stable_id = f"{stable_id}-{rank_idx}"
        used_ids.add(stable_id)

        tracks = curate_tracklist(
            candidates,
            size=size,
            min_size=min(30, min_artists),
            key=stable_id,
            rotation_bucket=week,
            related=related,
            audio=audio,
        )
        if not tracks:
            continue

        if best_entry:
            matched_catalog.add(best_entry["id"])
            name = best_entry["name"]
            desc = trim_description(best_entry.get("description") or "")
            channels = [c for c in best_entry.get("channels") or [] if c in CHANNEL_BY_KEY]
            if not channels:
                channels = channels_for_genres(top_genres(tracks, 6), 2) or ["indie-alternative"]
            moods = list(best_entry.get("moods") or [])
            moments = list(best_entry.get("moments") or [])
            region = best_entry.get("region")
            tier = int(best_entry.get("tier") or (1 if rank_idx < 120 else 2))
        else:
            name, desc, channels, moods, moments, region = _fallback_metadata(
                tracks, global_genre_freq, total_tracks, artist_areas, entity_tags, used_names, stable_id,
            )
            tier = 1 if rank_idx < 100 else 2
            evidence_records.append({
                "id": stable_id,
                "coreIds": cluster["core_ids"],
                "fallbackName": name,
                "topArtists": _featured_artists(tracks, 12),
                "topTracks": [f"{t['artistName']} - {t['title']}" for t in tracks[:12]],
                "topGenres": top_genres(tracks, 8),
                "era": era_bounds(tracks),
                "region": region,
                "suggestedChannels": channels,
                "suggestedMoods": moods,
                "cohesion": round(cluster["cohesion"], 3),
                "artistCount": cluster["artist_count"],
            })

        items.append(EditorialItem(
            id=stable_id,
            name=name,
            description=desc,
            archetype="scene",
            tier=tier,
            channels=channels,
            tracks=tracks,
            moods=moods,
            moments=moments,
            genres=top_genres(tracks, 5),
            era=era_bounds(tracks),
            region=region,
            cover_style="scene",
            prefer_album_cover=True,
            rotation_kind="weekly",
        ))

    if evidence_path is not None:
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        with evidence_path.open("w", encoding="utf-8") as handle:
            for rec in evidence_records:
                handle.write(json.dumps(rec, separators=(",", ":"), ensure_ascii=False))
                handle.write("\n")

    return items
