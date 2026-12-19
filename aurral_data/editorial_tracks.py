import hashlib
import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date
from pathlib import Path

import duckdb
import numpy as np

from acoustic import AUDIO_DIMS, audio_distance, energy_valence
from genres import genre_key
from songs import (
    CLEAN_TYPES,
    MIX,
    NOISE_TITLE_PATTERN,
    PICK,
    PLAIN,
    REISSUE_TITLE_PATTERN,
    VARIOUS_ARTISTS,
    song_key,
)

ROTATION_SLOTS = 5
ACOUSTIC_TITLE_RE = re.compile(r"\b(?:acoustic|unplugged|stripped)\b", re.I)
INSTRUMENTAL_TITLE_RE = re.compile(r"\binstrumental\b", re.I)
TITLE_SPLIT_RE = re.compile(r"\s+(?:[(\[]|[-–] )")
NON_WORD_RE = re.compile(r"[\W_]+")


def hash_fraction(key: str) -> float:
    return (int.from_bytes(hashlib.blake2s(key.encode(), digest_size=6).digest(), "big") + 1) / (2**48 + 1)


def fnv1a_32(text: str) -> int:
    h = 0x811C9DC5
    for byte in text.encode("utf-8"):
        h = ((h ^ byte) * 0x01000193) & 0xFFFFFFFF
    return h


def signature_artists(tracks: list[dict], limit: int = 6) -> list[int]:
    seen: list[int] = []
    used: set[str] = set()
    for track in tracks:
        aid = track.get("artistId")
        if not aid or aid in used:
            continue
        used.add(aid)
        seen.append(fnv1a_32(aid))
        if len(seen) == limit:
            break
    return seen


def clean_title_key(title: str) -> str:
    head = TITLE_SPLIT_RE.split(title.strip(), maxsplit=1)[0]
    return NON_WORD_RE.sub("", head.casefold())


def build_editorial_tracks(
    con: duckdb.DuckDBPyConnection,
    today: date,
    excluded: set[str],
) -> None:
    has_genre_counts = (
        con.execute("SELECT count(*) FROM ed_genre_counts").fetchone()[0] > 0
        if _temp_exists(con, "ed_genre_counts")
        else False
    )
    if has_genre_counts:
        con.execute("""
            CREATE OR REPLACE TEMP TABLE ed_clean_genres AS
            WITH ranked AS (
                SELECT artist, genre, count, max(count) OVER (PARTITION BY artist) AS top
                FROM ed_genre_counts WHERE count > 0
            )
            SELECT artist, list(genre ORDER BY count DESC, genre) AS genres
            FROM ranked
            WHERE (count >= 2 OR top <= 2) AND count >= top * 0.15
            GROUP BY artist
        """)
    else:
        con.execute("""
            CREATE OR REPLACE TEMP TABLE ed_clean_genres AS
            SELECT id AS artist, coalesce(genres, []) AS genres FROM core
        """)

    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE editorial_tracks AS
        WITH base AS (
            SELECT r.artist, r.recording, r.title, r.durationMs, r.rg, r.official,
                   s.title AS album_title, s.cover, s.type AS rg_type,
                   coalesce(s.secondaryTypes, []) AS secondary_types,
                   s.firstReleaseDate AS release_date,
                   try_cast(left(s.firstReleaseDate, 4) AS INTEGER) AS album_year,
                   (s.artistId = '{VARIOUS_ARTISTS}'::UUID) AS is_va,
                   st.listeners,
                   {song_key("r.title")} AS song,
                   {PICK} AS pick_rank,
                   {PLAIN} AS is_plain,
                   {MIX} AS is_mix
            FROM recordings r
            JOIN summaries s ON s.rg = r.rg
            JOIN recording_stats st ON st.recording = r.recording
            WHERE NOT s.bootlegOnly
              AND r.artist IS NOT NULL
              AND r.artist NOT IN (SELECT unnest($excluded::UUID[]))
              AND length(trim(coalesce(r.title, ''))) > 0
              AND length(trim(coalesce(s.title, ''))) > 0
              AND (r.durationMs IS NULL OR r.durationMs >= 60000)
              AND (s.firstReleaseDate IS NULL OR s.firstReleaseDate <= $today)
              AND NOT regexp_matches(r.title, $noise, 'i')
        ), per_recording AS (
            SELECT artist, recording, listeners, song,
                   arg_max(title, pick_rank) AS title,
                   arg_max(durationMs, pick_rank) AS duration_ms,
                   arg_max(rg, pick_rank) AS album_id,
                   arg_max(album_title, pick_rank) AS album_title,
                   arg_max(cover, pick_rank) AS cover,
                   arg_max(rg_type, pick_rank) AS rg_type,
                   arg_max(secondary_types, pick_rank) AS secondary_types,
                   arg_max(release_date, pick_rank) AS release_date,
                   arg_max(album_year, pick_rank) AS album_year,
                   arg_max(is_va, pick_rank) AS is_va,
                   arg_max(is_plain, pick_rank) AS is_plain,
                   arg_max(is_mix, pick_rank) AS is_mix,
                   bool_or(official) AS official,
                   min(album_year) FILTER (
                       WHERE official AND is_plain AND album_year BETWEEN 1900 AND $max_year
                   ) AS orig_year
            FROM base
            GROUP BY artist, recording, listeners, song
        ), song_years AS (
            SELECT artist, song,
                   min(orig_year) AS first_studio_year,
                   min(release_date) FILTER (WHERE official AND is_plain AND length(release_date) >= 4) AS first_studio_date
            FROM per_recording
            GROUP BY artist, song
        ), deduped AS (
            SELECT p.*,
                   coalesce(sy.first_studio_year, p.album_year) AS year,
                   sy.first_studio_date,
                   first_value(p.listeners) OVER (PARTITION BY p.artist, p.song ORDER BY p.listeners DESC, p.recording) AS song_listeners,
                   row_number() OVER (
                       PARTITION BY p.artist, p.song
                       ORDER BY (p.is_plain AND p.official) DESC, (NOT p.is_mix) DESC, p.listeners DESC, p.recording
                   ) AS variant
            FROM per_recording p
            LEFT JOIN song_years sy ON sy.artist = p.artist AND sy.song = p.song
        )
        SELECT d.recording,
               d.recording::VARCHAR AS recording_id,
               d.artist,
               d.artist::VARCHAR AS artist_id,
               c.name AS artist_name,
               c.image AS artist_image,
               coalesce(g.genres, c.genres, []) AS genres,
               d.title,
               d.song,
               d.duration_ms,
               d.album_id,
               d.album_id::VARCHAR AS album_id_str,
               d.album_title,
               d.cover,
               d.release_date,
               d.first_studio_date,
               d.year,
               shown(d.song_listeners) AS listeners,
               d.song_listeners AS raw_listeners,
               coalesce(ast.listeners, 0) AS artist_listeners,
               d.official,
               (d.is_plain AND d.official) AS is_studio,
               list_contains(d.secondary_types, 'Live') AS is_live,
               list_contains(d.secondary_types, 'Soundtrack') AS is_soundtrack,
               list_contains(d.secondary_types, 'Remix') AS is_remix,
               d.is_va,
               (regexp_matches(d.title, $reissue, 'i') OR regexp_matches(d.album_title, $reissue, 'i')) AS is_reissue,
               regexp_matches(d.title, '\\b(?:acoustic|unplugged|stripped)\\b', 'i') AS is_acoustic_title,
               regexp_matches(d.title, '\\binstrumental\\b', 'i') AS is_instrumental_title
        FROM deduped d
        JOIN core c ON c.id = d.artist
        LEFT JOIN ed_clean_genres g ON g.artist = d.artist
        LEFT JOIN artist_stats ast ON ast.artist = d.artist
        WHERE d.variant = 1 AND length(trim(coalesce(c.name, ''))) > 0
    """, {
        "excluded": sorted(excluded),
        "today": today.isoformat(),
        "max_year": today.year,
        "noise": NOISE_TITLE_PATTERN,
        "reissue": REISSUE_TITLE_PATTERN,
    })


def _temp_exists(con: duckdb.DuckDBPyConnection, name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM duckdb_tables() WHERE table_name = ? LIMIT 1", [name]
    ).fetchone()
    return row is not None


def load_related_graph(path: Path | None, min_score: float = 0.05) -> dict[str, dict[str, float]]:
    if path is None or not path.exists():
        return {}
    con = duckdb.connect()
    con.execute("SET memory_limit = '2GB'")
    try:
        rows = con.execute(
            "SELECT seed::VARCHAR, neighbor::VARCHAR, score::DOUBLE FROM read_parquet(?) WHERE score >= ?",
            [str(path), min_score],
        ).fetchall()
    finally:
        con.close()
    graph: dict[str, dict[str, float]] = {}
    for seed, neighbor, score in rows:
        graph.setdefault(seed, {})[neighbor] = float(score)
    return graph


class AudioVectors(Mapping[str, tuple[float, ...]]):
    __slots__ = ("_keys", "_vals")

    def __init__(self, keys: np.ndarray, vals: np.ndarray) -> None:
        if len(keys) > 1 and not bool(np.all(keys[:-1] <= keys[1:])):
            order = np.argsort(keys)
            keys = keys[order]
            vals = vals[order]
        self._keys = keys
        self._vals = vals

    def _index(self, key: object) -> int:
        if not isinstance(key, str) or len(self._keys) == 0:
            return -1
        try:
            raw = key.encode("ascii")
        except UnicodeEncodeError:
            return -1
        idx = int(np.searchsorted(self._keys, raw))
        if idx < len(self._keys) and self._keys[idx] == raw:
            return idx
        return -1

    def __getitem__(self, key: str) -> tuple[float, ...]:
        idx = self._index(key)
        if idx < 0:
            raise KeyError(key)
        return tuple(self._vals[idx].tolist())

    def get(self, key: str, default=None):
        idx = self._index(key)
        if idx < 0:
            return default
        return tuple(self._vals[idx].tolist())

    def __contains__(self, key: object) -> bool:
        return self._index(key) >= 0

    def __len__(self) -> int:
        return int(len(self._keys))

    def __iter__(self):
        for raw in self._keys:
            yield raw.decode("ascii")


def _audio_vectors_from_arrays(arrs: Mapping[str, np.ndarray]) -> AudioVectors:
    keys = np.asarray(arrs["recording"], dtype="S36")
    if len(keys) == 0:
        return AudioVectors(keys, np.empty((0, len(AUDIO_DIMS)), dtype=np.float32))
    vals = np.column_stack([arrs[dim].astype(np.float32, copy=False) for dim in AUDIO_DIMS])
    return AudioVectors(keys, vals)


def load_recording_audio(
    path: Path | None,
    con: duckdb.DuckDBPyConnection | None = None,
) -> Mapping[str, tuple[float, ...]]:
    if path is None or not path.exists():
        return {}
    cols = ", ".join(f"a.{dim}" for dim in AUDIO_DIMS)
    if con is not None:
        arrs = con.execute(
            f"""
            SELECT a.recording::VARCHAR AS recording, {cols}
            FROM read_parquet(?) a
            SEMI JOIN editorial_tracks t ON a.recording = t.recording
            """,
            [str(path)],
        ).fetchnumpy()
        return _audio_vectors_from_arrays(arrs)
    local = duckdb.connect()
    local.execute("SET memory_limit = '2GB'")
    try:
        arrs = local.execute(
            f"SELECT a.recording::VARCHAR AS recording, {cols} FROM read_parquet(?) a",
            [str(path)],
        ).fetchnumpy()
    finally:
        local.close()
    return _audio_vectors_from_arrays(arrs)


def playlist_energy_valence(
    tracks: list[dict],
    audio: Mapping[str, tuple[float, ...]] | None,
) -> tuple[int | None, int | None]:
    if not tracks or not audio:
        return None, None
    pairs = [energy_valence(audio[t["recordingId"]]) for t in tracks if t.get("recordingId") in audio]
    if len(pairs) < max(3, int(len(tracks) * 0.30)):
        return None, None
    avg_e = round(sum(e for e, _ in pairs) / len(pairs))
    avg_v = round(sum(v for _, v in pairs) / len(pairs))
    return avg_e, avg_v


def to_track_dict(row: Mapping[str, object]) -> dict:
    return {
        "artistId": row["artistId"],
        "artistName": row["artistName"],
        "genres": list(row.get("genres") or []),
        "recordingId": row["recordingId"],
        "title": row["title"],
        "durationMs": row.get("durationMs"),
        "albumId": row["albumId"],
        "albumTitle": row["albumTitle"],
        "cover": row.get("cover"),
        "year": row.get("year"),
        "listeners": int(row.get("listeners") or 0),
    }


def _transition_affinity(
    prev: dict,
    cand: dict,
    related: Mapping[str, Mapping[str, float]] | None,
    audio: Mapping[str, tuple[float, ...]] | None = None,
    target_energy: float | None = None,
    energy_arc: str = "wave",
) -> float:
    score = 0.0
    if related:
        prev_edges = related.get(prev["recordingId"])
        if prev_edges:
            score += 4.0 * prev_edges.get(cand["recordingId"], 0.0)
        cand_edges = related.get(cand["recordingId"])
        if cand_edges:
            score += 4.0 * cand_edges.get(prev["recordingId"], 0.0)
    if audio:
        v1 = audio.get(prev["recordingId"])
        v2 = audio.get(cand["recordingId"])
        if v1 and v2:
            dist = audio_distance(v1, v2)
            score += (3.2 if energy_arc == "steady" else 2.4) * (1.0 - dist)
        if v2 and target_energy is not None:
            e2, _ = energy_valence(v2)
            score -= abs(e2 - target_energy) / 10.0
    g1 = {genre_key(g) for g in prev.get("genres") or []}
    g2 = {genre_key(g) for g in cand.get("genres") or []}
    if g1 and g2:
        score += 1.2 * (len(g1 & g2) / len(g1 | g2))
    y1, y2 = prev.get("year"), cand.get("year")
    if y1 and y2:
        score += 0.5 / (1.0 + abs(y1 - y2) / 12.0)
    if prev["artistId"] == cand["artistId"]:
        score -= 5.0
    return score


def _arc_target_energy(energy_arc: str, progress: float, lo: float, hi: float) -> float | None:
    if energy_arc == "ramp":
        return lo + (hi - lo) * progress
    if energy_arc == "settle":
        return hi - (hi - lo) * progress
    return None


def sequence_tracks(
    tracks: list[dict],
    *,
    key: str,
    opener_rotation: int = 0,
    related: Mapping[str, Mapping[str, float]] | None = None,
    audio: Mapping[str, tuple[float, ...]] | None = None,
    energy_arc: str = "wave",
    anchor_count: int = 5,
) -> list[dict]:
    if len(tracks) <= 2:
        return list(tracks)
    hook_pool = min(len(tracks), max(anchor_count, 6))
    arc_energies = (
        [energy_valence(audio[t["recordingId"]])[0] for t in tracks if t["recordingId"] in audio]
        if audio
        else []
    )
    lo_e = float(min(arc_energies)) if arc_energies else 20.0
    hi_e = float(max(arc_energies)) if arc_energies else 90.0
    if audio and arc_energies and energy_arc in ("ramp", "settle"):
        target_start = _arc_target_energy(energy_arc, 0.0, lo_e, hi_e) or lo_e
        scored_openers = sorted(
            range(len(tracks)),
            key=lambda i: abs(
                (energy_valence(audio[tracks[i]["recordingId"]])[0] if tracks[i]["recordingId"] in audio else target_start)
                - target_start
            ),
        )
        opener_idx = scored_openers[int(hash_fraction(f"{key}:opener:{opener_rotation}") * min(3, len(scored_openers)))]
    else:
        opener_idx = int(hash_fraction(f"{key}:opener:{opener_rotation}") * hook_pool)
    ordered = [tracks[opener_idx]]
    remaining = [t for i, t in enumerate(tracks) if i != opener_idx]
    lead_hooks = remaining[: max(0, min(anchor_count - 1, len(remaining)))]
    rest = remaining[len(lead_hooks):]
    total = len(tracks)

    def greedy_chain(pool: list[dict]) -> None:
        left = list(pool)
        while left:
            prev = ordered[-1]
            progress = len(ordered) / max(1, total - 1)
            target_e = _arc_target_energy(energy_arc, progress, lo_e, hi_e) if arc_energies else None
            best_i = max(
                range(len(left)),
                key=lambda i: (
                    _transition_affinity(prev, left[i], related, audio, target_e, energy_arc),
                    -i,
                ),
            )
            ordered.append(left.pop(best_i))

    greedy_chain(lead_hooks)
    greedy_chain(rest)
    return ordered


def curate_tracklist(
    candidates: Iterable[tuple[float, dict]],
    *,
    size: int,
    min_size: int | None = None,
    key: str,
    rotation_bucket: int,
    max_per_artist: int = 1,
    distinct_titles: bool = False,
    shape_popularity: bool = True,
    related: Mapping[str, Mapping[str, float]] | None = None,
    audio: Mapping[str, tuple[float, ...]] | None = None,
    energy_arc: str = "wave",
    opener_rotation: int | None = None,
) -> list[dict]:
    artist_counts: Counter[str] = Counter()
    seen_recordings: set[str] = set()
    seen_songs: set[tuple[str, str]] = set()
    seen_titles: set[str] = set()
    pool: list[tuple[float, dict]] = []

    for base_score, track in sorted(candidates, key=lambda pair: (-pair[0], pair[1]["recordingId"])):
        rid = track["recordingId"]
        aid = track["artistId"]
        tkey = clean_title_key(track["title"])
        if rid in seen_recordings or artist_counts[aid] >= max_per_artist:
            continue
        if (aid, tkey) in seen_songs:
            continue
        if distinct_titles and tkey and tkey in seen_titles:
            continue
        seen_recordings.add(rid)
        seen_songs.add((aid, tkey))
        if tkey:
            seen_titles.add(tkey)
        artist_counts[aid] += 1
        pool.append((base_score, track))
        if len(pool) >= size * 4:
            break

    floor = size if min_size is None else min(size, min_size)
    if len(pool) < floor:
        return []
    target = min(size, len(pool))

    def rotated_order(items: list[tuple[float, dict]], spread: float, band: str) -> list[dict]:
        scored = []
        for rank, (base_score, track) in enumerate(items):
            seed = f"{key}:{band}:{track['recordingId']}"
            offset = int(hash_fraction(seed) * ROTATION_SLOTS)
            turn = f"{seed}:{(rotation_bucket + offset) // ROTATION_SLOTS}"
            jitter = -math.log(hash_fraction(turn)) * (1.0 + rank / spread)
            scored.append((jitter / max(0.25, math.log1p(max(0.0, base_score)) + 1.0), track))
        scored.sort(key=lambda pair: pair[0])
        return [track for _, track in scored]

    if not shape_popularity or len(pool) <= target + 5:
        picked = rotated_order(pool, max(12.0, target * 0.4), "all")[:target]
    else:
        n_anchors = max(6, round(target * 0.30))
        n_gems = max(4, round(target * 0.25))
        n_staples = max(0, target - n_anchors - n_gems)

        by_pop = sorted(pool[: target * 3], key=lambda pair: (-pair[1].get("listeners", 0), -pair[0]))
        anchor_cut = max(n_anchors * 2, len(by_pop) // 3)
        gem_cut = max(anchor_cut + n_staples, (len(by_pop) * 2) // 3)

        anchors_pool = by_pop[:anchor_cut]
        staples_pool = by_pop[anchor_cut:gem_cut]
        gems_pool = by_pop[gem_cut:]

        picked = []
        used: set[str] = set()

        def take(items: list[dict], count: int) -> None:
            for item in items:
                if item["recordingId"] in used:
                    continue
                used.add(item["recordingId"])
                picked.append(item)
                if len(picked) == count:
                    break

        take(rotated_order(anchors_pool, 10.0, "a"), n_anchors)
        take(rotated_order(staples_pool, 18.0, "s"), n_anchors + n_staples)
        take(rotated_order(gems_pool, 24.0, "g"), target)
        if len(picked) < target:
            take(rotated_order(pool, 18.0, "f"), target)

    return sequence_tracks(
        picked[:target],
        key=key,
        opener_rotation=rotation_bucket if opener_rotation is None else opener_rotation,
        related=related,
        audio=audio,
        energy_arc=energy_arc,
    )
