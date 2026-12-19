from collections import Counter, defaultdict
from dataclasses import dataclass
from zlib import crc32

import duckdb

from songs import NOISE_TITLE_PATTERN, VARIOUS_ARTISTS, song_key

PLAYLIST_SIZE = 30
TRACKS_PER_ARTIST = 8
RELATED_GENRES = 4
SEASONAL_TAGS = {"christmas", "christmas-music", "holiday", "holiday-music", "halloween"}


def ranked_tracks(con: duckdb.DuckDBPyConnection, artists: set[str]) -> dict[str, dict]:
    if not artists:
        return {}
    cursor = con.execute(f"""
        WITH selected AS (
            SELECT artist, from_json(tracks, '[{{"recordingId":"VARCHAR","title":"VARCHAR",
                    "albumId":"UUID","durationMs":"BIGINT","listeners":"BIGINT"}}]') AS songs
            FROM piece_tracks WHERE artist IN (SELECT unnest(?::UUID[]))
        ), ranked AS (
            SELECT artist, unnest(songs) AS track, generate_subscripts(songs, 1) AS rank FROM selected
        ), original_years AS (
            SELECT r.artist, {song_key("r.title")} AS song,
                   min(try_cast(left(s.firstReleaseDate, 4) AS INTEGER)) AS first_year
            FROM recordings r JOIN summaries s ON s.rg = r.rg
            WHERE r.artist IN (SELECT unnest(?::UUID[]))
              AND r.official AND NOT s.bootlegOnly
              AND s.type IN ('Album', 'EP', 'Single') AND len(s.secondaryTypes) = 0
              AND (s.artistId IS NULL OR s.artistId <> '{VARIOUS_ARTISTS}'::UUID)
              AND s.firstReleaseDate IS NOT NULL AND s.firstReleaseDate <= current_date::VARCHAR
              AND try_cast(left(s.firstReleaseDate, 4) AS INTEGER) BETWEEN 1900 AND year(current_date)
            GROUP BY r.artist, song
        ), eligible AS (
            SELECT r.artist, r.rank, struct_pack(
                recordingId := r.track.recordingId, title := r.track.title, durationMs := r.track.durationMs,
                albumId := s.rg::VARCHAR, albumTitle := s.title, cover := s.cover,
                year := coalesce(oy.first_year, try_cast(left(s.firstReleaseDate, 4) AS INTEGER)),
                listeners := coalesce(r.track.listeners, 0)
            ) AS song
            FROM ranked r JOIN summaries s ON s.rg = r.track.albumId
            LEFT JOIN original_years oy ON oy.artist = r.artist AND oy.song = {song_key("r.track.title")}
            WHERE NOT s.bootlegOnly AND s.type IN ('Album', 'EP', 'Single') AND len(s.secondaryTypes) = 0
              AND (s.artistId IS NULL OR s.artistId <> '{VARIOUS_ARTISTS}'::UUID)
              AND (len(s.releaseStatuses) = 0 OR list_contains(s.releaseStatuses, 'Official'))
              AND (s.firstReleaseDate IS NULL OR s.firstReleaseDate <= current_date::VARCHAR)
              AND length(trim(s.title)) > 0 AND r.track.recordingId IS NOT NULL AND length(trim(r.track.title)) > 0
              AND NOT regexp_matches(r.track.title, ?, 'i')
              AND (r.track.durationMs IS NULL OR r.track.durationMs >= 60000)
        ), spread AS (
            SELECT artist, rank, song,
                   row_number() OVER (PARTITION BY artist ORDER BY rank) AS position,
                   row_number() OVER (PARTITION BY artist, song.year // 10 ORDER BY rank DESC) AS in_decade
            FROM eligible
        ), picks AS (
            SELECT artist, rank, song FROM spread
            QUALIFY row_number() OVER (PARTITION BY artist ORDER BY position > 2, in_decade, rank DESC) <= ?
        ), grouped AS (
            SELECT artist, list(song ORDER BY rank) AS tracks FROM picks GROUP BY artist
        )
        SELECT artist::VARCHAR, coalesce(c.genres, []), tracks FROM grouped JOIN core c ON c.id = artist
    """, [sorted(artists), sorted(artists), NOISE_TITLE_PATTERN, TRACKS_PER_ARTIST])
    result = {}
    while batch := cursor.fetchmany(1000):
        for artist, genres, tracks in batch:
            result[artist] = {"genres": genres, "tracks": tracks}
    return result


def editions(key: str, artists: list[dict], images: dict[str, str]) -> list[dict]:
    decades = defaultdict(list)
    for artist in artists:
        years = {track["year"] for track in artist["tracks"] if track["year"] and track["year"] >= 1900}
        for decade in {year // 10 * 10 for year in years}:
            decades[decade].append(artist)
    groups = {"essentials": artists, "deep-cuts": [a for a in artists if len(a["tracks"]) > 2]}
    groups.update(sorted(decades.items(), reverse=True))
    used = set()
    result = []
    for kind, eligible in groups.items():
        if len(eligible) < PLAYLIST_SIZE:
            continue
        choices = [a["id"] for a in eligible if images.get(a["id"]) and images[a["id"]] not in used][:8]
        lead = choices[crc32(f"{key}:{kind}".encode()) % len(choices)] if choices else None
        image = images.get(lead)
        if image:
            used.add(image)
        result.append({"kind": kind, "artistId": lead, "image": image})
    return result


@dataclass
class Genre:
    key: str
    name: str
    artists: list[dict]
    editions: list[dict]
    related: list[str]
    popularity: int

    def summary(self) -> dict:
        return {"key": self.key, "name": self.name, "artists": len(self.artists), "related": self.related}


def genre_pools(con: duckdb.DuckDBPyConnection, genres: dict[str, tuple[str, list[dict]]]) -> dict[str, Genre]:
    candidates = {key: entry for key, entry in genres.items() if key not in SEASONAL_TAGS and len(entry[1]) >= PLAYLIST_SIZE}
    songs = ranked_tracks(con, {artist["id"] for _, members in candidates.values() for artist in members})
    artist_genres = defaultdict(set)
    pools = {}
    for key, (name, members) in sorted(candidates.items()):
        artists = [{"id": a["id"], "name": a["name"], **songs[a["id"]]}
                   for a in members if a["id"] in songs and a["name"]]
        if len(artists) < PLAYLIST_SIZE:
            continue
        for artist in artists:
            artist_genres[artist["id"]].add(key)
        popularity = sum(a["listeners"] or 0 for a in members if a["id"] in songs)
        choices = editions(key, artists, {a["id"]: a["image"] for a in members})
        pools[key] = Genre(key, name, artists, choices, [], popularity)
    for key, genre in pools.items():
        overlap = Counter(other for a in genre.artists for other in artist_genres[a["id"]] if other != key)
        related = [other for other, count in overlap.items() if count >= 3]
        related.sort(key=lambda other: (-overlap[other] / (len(genre.artists) + len(pools[other].artists)), other))
        genre.related = related[:RELATED_GENRES]
    return dict(sorted(pools.items(), key=lambda item: (-item[1].popularity, item[0])))
