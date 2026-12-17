"""Keyless supplementary catalogue entries from Deezer and the iTunes Search API.

This module is stdlib-only so it can run on hosts without the DuckDB build
dependencies. It writes a small SQLite database whose tables mirror the
search_index schemas, plus synthetic album/artist documents for the origin
server and ISRC/Deezer lookup rows for `/v1/ids`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEEZER_API = "https://api.deezer.com"
ITUNES_API = "https://itunes.apple.com/search"
MUSICBRAINZ_API = "https://musicbrainz.org/ws/2"
UA = os.environ.get(
    "SUPPLEMENTARY_UA",
    "AurralBrainzFork/0.1 (https://github.com/raheel-temp-gh/aurralbrainz)",
)
MIN_ARTIST_SCORE = 8
MIN_TITLE_SCORE = 8
MAX_FALLBACK_CANDIDATES = 2

NON_ALNUM_RE = re.compile(r"[^\w]+|_", re.UNICODE)
WORD_PUNCT_RE = re.compile(r"[^\w]|_", re.UNICODE)
LATIN_RUN_RE = re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]+")

_last_mb_call = 0.0
_last_request = 0.0
API_MIN_INTERVAL = float(os.environ.get("API_MIN_INTERVAL", "0.15"))


def _norm(text: str | None) -> str:
    raw = unicodedata.normalize("NFKC", text or "").casefold().replace("&", " and ")
    stripped = "".join(ch for ch in unicodedata.normalize("NFKD", raw) if unicodedata.category(ch) != "Mn")
    return " ".join(re.sub(r"[^\w]+|_", " ", stripped).split())


def _strip_diacritics(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", text).lower()
    return LATIN_RUN_RE.sub(
        lambda m: "".join(ch for ch in unicodedata.normalize("NFKD", m.group(0)) if unicodedata.category(ch) != "Mn"),
        nfkc,
    )


def fold_key(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        return ""
    folded = NON_ALNUM_RE.sub("", _strip_diacritics(raw).replace("&", " and "))
    return folded or raw.lower()


def folded_tokens(*texts: str) -> str:
    extras: list[str] = []
    seen: set[str] = set()
    for text in texts:
        if not text:
            continue
        for token in text.split():
            if not WORD_PUNCT_RE.search(token):
                continue
            compact = NON_ALNUM_RE.sub("", _strip_diacritics(token))
            if compact and compact not in seen:
                seen.add(compact)
                extras.append(compact)
    return " ".join(extras)[:400]


def _digit_id(value: int | str, width: int, label: str) -> str:
    number = int(value)
    if number < 0 or len(str(number)) > width:
        raise ValueError(f"{label} id {value!r} does not fit in {width} digits")
    return f"{number:0{width}d}"


def deezer_recording_id(track_id: int | str) -> str:
    return f"eeeeeeee-eeee-eeee-eeee-ee{_digit_id(track_id, 10, 'Deezer track')}"


def _deezer_wide_suffix(value: int | str, letter: str, label: str) -> str:
    text = str(int(value))
    if len(text) <= 9:
        return letter * 3 + _digit_id(value, 9, label)
    if len(text) == 10:
        return letter * 2 + text
    raise ValueError(f"{label} id {value!r} does not fit in 9 or 10 digits")


def deezer_album_id(album_id: int | str) -> str:
    return f"bbbbbbbb-bbbb-bbbb-bbbb-{_deezer_wide_suffix(album_id, 'b', 'Deezer album')}"


def deezer_artist_id(artist_id: int | str) -> str:
    return f"aaaaaaaa-aaaa-aaaa-aaaa-{_deezer_wide_suffix(artist_id, 'a', 'Deezer artist')}"


def deezer_release_id(album_id: int | str) -> str:
    return f"dddddddd-dddd-dddd-dddd-{_deezer_wide_suffix(album_id, 'd', 'Deezer album')}"


def deezer_album_source_id(album_id: str) -> int | None:
    suffix = album_id.rsplit("-", 1)[-1]
    if len(suffix) != 12 or not suffix.startswith("bb"):
        return None
    digits = suffix[3:] if suffix[2] == "b" else suffix[2:]
    return int(digits) if digits.isdigit() else None


def deezer_track_id(track_id: int | str) -> str:
    return f"cccccccc-cccc-cccc-cccc-cc{_digit_id(track_id, 10, 'Deezer track')}"


def itunes_recording_id(track_id: int | str) -> str:
    return f"ffffffff-ffff-ffff-ffff-ff{_digit_id(track_id, 10, 'iTunes track')}"


def itunes_album_id(collection_id: int | str) -> str:
    return f"fbfbfbfb-fbfb-fbfb-fbfb-fb{_digit_id(collection_id, 10, 'iTunes collection')}"


def itunes_artist_id(artist_id: int | str) -> str:
    return f"fafafafa-fafa-fafa-fafa-fa{_digit_id(artist_id, 10, 'iTunes artist')}"


def _request_json(url: str, *, params: dict | None = None, headers: dict | None = None, timeout: float = 15.0, tries: int = 3):
    global _last_request
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    last_error: Exception | None = None
    for attempt in range(tries):
        wait = API_MIN_INTERVAL - (time.monotonic() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, urllib.error.HTTPError) as error:
            last_error = error
            status = getattr(error, "code", None)
            if status in (400, 404):
                break
            time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"request failed for {url}: {last_error}")


def _score_candidate(candidate_title: str, candidate_artist: str, title: str, artist: str, album: str | None = None, candidate_album: str | None = None) -> int:
    title_n, artist_n = _norm(title), _norm(artist)
    ct, ca = _norm(candidate_title), _norm(candidate_artist)
    score = 0
    if ct == title_n:
        score += 12
    elif ct and title_n and (title_n in ct or ct in title_n):
        score += 6
    if ca == artist_n:
        score += 12
    elif ca and artist_n and (artist_n in ca or ca in artist_n):
        score += 6
    if album and candidate_album:
        an, can = _norm(album), _norm(candidate_album)
        if an == can:
            score += 3
        elif an and (an in can or can in an):
            score += 1
    return score


def _best_candidate(
    candidates: list[dict],
    title: str,
    artist: str,
    album: str | None,
    title_of,
    artist_of,
    album_of,
):
    title_n, artist_n = _norm(title), _norm(artist)
    scored = []
    for index, item in enumerate(candidates[:25]):
        candidate_title = title_of(item)
        candidate_artist = artist_of(item)
        score = _score_candidate(
            candidate_title,
            candidate_artist,
            title,
            artist,
            album,
            album_of(item),
        )
        ct = _norm(candidate_title)
        ca = _norm(candidate_artist)
        title_ok = ct == title_n or (bool(ct) and bool(title_n) and (title_n in ct or ct in title_n))
        artist_ok = ca == artist_n or (bool(ca) and bool(artist_n) and (artist_n in ca or ca in artist_n))
        if title_ok and artist_ok:
            scored.append((score, -index, item))
    if not scored:
        return None
    scored.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    return scored[0][2]


def _nested(item: dict, key: str, field: str) -> str:
    value = item.get(key)
    return str(value.get(field) or "") if isinstance(value, dict) else ""


def resolve_deezer(artist: str, title: str, album: str | None = None) -> dict | None:
    queries = [f'track:"{title}" artist:"{artist}"', f"{artist} {title}"]
    if album:
        queries.append(f'track:"{title}" artist:"{artist}" album:"{album}"')
    candidate = None
    for query in queries:
        try:
            payload = _request_json(f"{DEEZER_API}/search", params={"q": query, "limit": 25})
        except RuntimeError:
            continue
        candidate = _best_candidate(
            payload.get("data") or [],
            title,
            artist,
            album,
            lambda item: str(item.get("title") or ""),
            lambda item: _nested(item, "artist", "name"),
            lambda item: _nested(item, "album", "title"),
        )
        if candidate:
            break
    if not candidate:
        return None
    track_id = candidate.get("id")
    if not track_id:
        return None
    detail = candidate
    try:
        detail = _request_json(f"{DEEZER_API}/track/{track_id}")
    except RuntimeError:
        pass
    album_obj = detail.get("album") if isinstance(detail.get("album"), dict) else candidate.get("album") or {}
    album_id = album_obj.get("id")
    album_detail = {}
    if album_id:
        try:
            album_detail = _request_json(f"{DEEZER_API}/album/{album_id}")
        except RuntimeError:
            album_detail = {}
    cover = album_detail.get("cover_xl") or album_obj.get("cover_xl") or album_obj.get("cover_big") or album_obj.get("cover_medium") or album_obj.get("cover")
    release_date = album_detail.get("release_date") or album_obj.get("release_date") or ""
    genres = album_detail.get("genres", {}).get("data") if isinstance(album_detail.get("genres"), dict) else []
    return {
        "source": "deezer",
        "track_id": int(track_id),
        "title": str(detail.get("title") or detail.get("title_short") or candidate.get("title") or title).strip(),
        "artist": str((detail.get("artist") or candidate.get("artist") or {}).get("name") or artist).strip(),
        "artist_id": (detail.get("artist") or candidate.get("artist") or {}).get("id"),
        "album_id": int(album_id) if album_id else None,
        "album": str(album_detail.get("title") or album_obj.get("title") or album or title).strip(),
        "duration_ms": int(detail.get("duration") or candidate.get("duration") or 0) * 1000 or None,
        "isrc": str(detail.get("isrc") or "").strip() or None,
        "cover": cover,
        "release_date": release_date or None,
        "label": str(album_detail.get("label") or "").strip() or None,
        "upc": str(album_detail.get("upc") or "").strip() or None,
        "genre": str(genres[0].get("name")) if genres and isinstance(genres[0], dict) and genres[0].get("name") else None,
        "record_type": str(album_detail.get("record_type") or "album"),
        "track_number": detail.get("track_position") or 1,
    }


def resolve_itunes(artist: str, title: str, album: str | None = None) -> dict | None:
    terms = [f"{artist} {title}"]
    if album:
        terms.append(f"{artist} {title} {album}")
    candidate = None
    for term in terms:
        try:
            payload = _request_json(
                ITUNES_API,
                params={"term": term, "entity": "song", "limit": 25},
            )
        except RuntimeError:
            continue
        candidate = _best_candidate(
            payload.get("results") or [],
            title,
            artist,
            album,
            lambda item: str(item.get("trackName") or ""),
            lambda item: str(item.get("artistName") or ""),
            lambda item: str(item.get("collectionName") or ""),
        )
        if candidate:
            break
    if not candidate:
        return None
    artwork = str(candidate.get("artworkUrl100") or "")
    if artwork:
        artwork = artwork.replace("100x100bb", "600x600bb")
    return {
        "source": "itunes",
        "track_id": int(candidate["trackId"]),
        "title": str(candidate.get("trackName") or title).strip(),
        "artist": str(candidate.get("artistName") or artist).strip(),
        "artist_id": candidate.get("artistId"),
        "collection_id": int(candidate["collectionId"]) if candidate.get("collectionId") else None,
        "album": str(candidate.get("collectionName") or album or title).strip(),
        "duration_ms": int(candidate.get("trackTimeMillis") or 0) or None,
        "cover": artwork or None,
        "release_date": str(candidate.get("releaseDate") or "")[:10] or None,
        "genre": candidate.get("primaryGenreName"),
        "track_number": candidate.get("trackNumber") or 1,
    }


def fetch_deezer_album_tracks(album_id: int | str) -> list[dict]:
    tracks: list[dict] = []
    url = f"{DEEZER_API}/album/{album_id}/tracks"
    params = {"limit": 100}
    for _ in range(10):
        payload = _request_json(url, params=params)
        data = payload.get("data") or []
        tracks.extend(data)
        next_url = payload.get("next")
        if not next_url or not data:
            break
        url = str(next_url)
        params = None
    return tracks


def resolve_deezer_album(album_id: int | str) -> dict:
    album = _request_json(f"{DEEZER_API}/album/{album_id}")
    try:
        raw_tracks = fetch_deezer_album_tracks(album_id)
    except RuntimeError:
        raw_tracks = (album.get("tracks") or {}).get("data") or []
    if not raw_tracks:
        raw_tracks = (album.get("tracks") or {}).get("data") or []
    artist = album.get("artist") if isinstance(album.get("artist"), dict) else {}
    album_artist_id = artist.get("id")
    album_artist_name = str(artist.get("name") or "").strip()
    genres = album.get("genres", {}).get("data") if isinstance(album.get("genres"), dict) else []
    cover = album.get("cover_xl") or album.get("cover_big") or album.get("cover_medium") or album.get("cover")
    tracks = []
    for index, item in enumerate(raw_tracks):
        if not isinstance(item, dict) or not item.get("id"):
            continue
        track_artist = item.get("artist") if isinstance(item.get("artist"), dict) else artist
        tracks.append({
            "track_id": int(item["id"]),
            "title": str(item.get("title") or item.get("title_short") or "").strip(),
            "artist_id": track_artist.get("id"),
            "artist_name": str(track_artist.get("name") or album_artist_name).strip(),
            "duration_ms": int(item.get("duration") or 0) * 1000 or None,
            "isrc": str(item.get("isrc") or "").strip() or None,
            "track_position": int(item.get("track_position") or index + 1),
            "disk_number": int(item.get("disk_number") or 1),
        })
    return {
        "source": "deezer",
        "source_id": int(album_id),
        "album_id": deezer_album_id(album_id),
        "title": str(album.get("title") or "").strip(),
        "artist_id": album_artist_id,
        "artist_name": album_artist_name,
        "record_type": str(album.get("record_type") or "album"),
        "release_date": album.get("release_date") or None,
        "label": str(album.get("label") or "").strip() or None,
        "upc": str(album.get("upc") or "").strip() or None,
        "cover": cover,
        "genre": str(genres[0].get("name")) if genres and isinstance(genres[0], dict) and genres[0].get("name") else None,
        "nb_tracks": album.get("nb_tracks"),
        "tracks": tracks,
    }


def resolve_itunes_album(collection_id: int | str) -> dict:
    payload = _request_json(
        "https://itunes.apple.com/lookup",
        params={"id": collection_id, "entity": "song", "limit": 200},
    )
    results = payload.get("results") or []
    collection = next((item for item in results if isinstance(item, dict) and item.get("wrapperType") == "collection"), None)
    songs = [item for item in results if isinstance(item, dict) and item.get("wrapperType") == "track"]
    if collection is None and songs:
        collection = songs[0]
    if not collection:
        raise RuntimeError(f"iTunes album {collection_id} not found")
    artwork = str(collection.get("artworkUrl100") or "")
    if artwork:
        artwork = artwork.replace("100x100bb", "600x600bb")
    tracks = []
    for index, song in enumerate(songs):
        song_artwork = str(song.get("artworkUrl100") or "")
        if song_artwork:
            song_artwork = song_artwork.replace("100x100bb", "600x600bb")
        tracks.append({
            "track_id": int(song["trackId"]),
            "title": str(song.get("trackName") or "").strip(),
            "artist_id": song.get("artistId"),
            "artist_name": str(song.get("artistName") or collection.get("artistName") or "").strip(),
            "duration_ms": int(song.get("trackTimeMillis") or 0) or None,
            "isrc": None,
            "track_position": int(song.get("trackNumber") or index + 1),
            "disk_number": int(song.get("discNumber") or 1),
            "cover": song_artwork or artwork or None,
        })
    return {
        "source": "itunes",
        "source_id": int(collection_id),
        "album_id": itunes_album_id(collection_id),
        "title": str(collection.get("collectionName") or "").strip(),
        "artist_id": collection.get("artistId"),
        "artist_name": str(collection.get("artistName") or "").strip(),
        "record_type": "album",
        "release_date": str(collection.get("releaseDate") or "")[:10] or None,
        "label": None,
        "upc": None,
        "cover": artwork or None,
        "genre": collection.get("primaryGenreName"),
        "nb_tracks": collection.get("trackCount") or len(tracks),
        "tracks": tracks,
    }


def _query_matches_text(text: str, query: str) -> bool:
    tokens = _norm(query).split()
    if not tokens:
        return False
    words = _norm(text).split()
    compact = "".join(words)
    for token in tokens:
        if any(word.startswith(token) for word in words):
            continue
        if len(token) > 2 and token in compact:
            continue
        return False
    return True


def _score_album_match(title: str, artist: str, query: str) -> int:
    title_n, artist_n = _norm(title), _norm(artist)
    query_n = _norm(query)
    score = 0
    if title_n == query_n:
        score += 20
    elif title_n and query_n.startswith(title_n):
        score += 12
    elif title_n and title_n in query_n:
        score += 10
    elif title_n.startswith(query_n):
        score += 10
    elif query_n and query_n in title_n:
        score += 6
    if artist_n and artist_n in query_n:
        score += 4
    return score


def search_deezer_albums(query: str, limit: int = 50) -> list[dict]:
    try:
        payload = _request_json(f"{DEEZER_API}/search/album", params={"q": query, "limit": limit})
    except RuntimeError:
        return []
    results = []
    for item in payload.get("data") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        artist = item.get("artist") if isinstance(item.get("artist"), dict) else {}
        title = str(item.get("title") or "").strip()
        artist_name = str(artist.get("name") or "").strip()
        if not _query_matches_text(f"{title} {artist_name}", query):
            continue
        results.append({
            "source": "deezer",
            "source_id": int(item["id"]),
            "album_id": deezer_album_id(item["id"]),
            "title": title,
            "artist_name": artist_name,
            "artist_id": artist.get("id"),
            "nb_tracks": item.get("nb_tracks"),
            "cover": item.get("cover_xl") or item.get("cover_big") or item.get("cover_medium") or item.get("cover"),
            "score": _score_album_match(title, artist_name, query),
        })
    results.sort(key=lambda item: (-item["score"], -(item.get("nb_tracks") or 0), item["source_id"]))
    return results


def search_itunes_albums(query: str, limit: int = 25) -> list[dict]:
    try:
        payload = _request_json("https://itunes.apple.com/search", params={"term": query, "entity": "album", "limit": limit})
    except RuntimeError:
        return []
    results = []
    for item in payload.get("results") or []:
        if not isinstance(item, dict) or not item.get("collectionId"):
            continue
        title = str(item.get("collectionName") or "").strip()
        artist_name = str(item.get("artistName") or "").strip()
        if not _query_matches_text(f"{title} {artist_name}", query):
            continue
        results.append({
            "source": "itunes",
            "source_id": int(item["collectionId"]),
            "album_id": itunes_album_id(item["collectionId"]),
            "title": title,
            "artist_name": artist_name,
            "artist_id": item.get("artistId"),
            "nb_tracks": item.get("trackCount"),
            "cover": str(item.get("artworkUrl100") or "").replace("100x100bb", "600x600bb") or None,
            "score": _score_album_match(title, artist_name, query),
        })
    results.sort(key=lambda item: (-item["score"], -(item.get("nb_tracks") or 0), item["source_id"]))
    return results


def _musicbrainz_get(path: str, params: dict) -> dict:
    global _last_mb_call
    wait = 1.05 - (time.monotonic() - _last_mb_call)
    if wait > 0:
        time.sleep(wait)
    try:
        return _request_json(f"{MUSICBRAINZ_API}/{path}", params={"fmt": "json", **params}, timeout=20.0, tries=5)
    finally:
        _last_mb_call = time.monotonic()


def resolve_mb_recording(artist: str, title: str) -> dict | None:
    try:
        payload = _musicbrainz_get(
            "recording",
            {"query": f'recording:"{title}" AND artist:"{artist}"', "limit": 5},
        )
    except RuntimeError:
        return None
    title_n, artist_n = _norm(title), _norm(artist)
    matches = []
    for recording in payload.get("recordings") or []:
        rec_title = _norm(recording.get("title"))
        credits = recording.get("artist-credit") or []
        credit_names = [_norm(str(c.get("name") or "")) for c in credits if isinstance(c, dict)]
        artist_id = None
        for credit in credits:
            if isinstance(credit, dict) and isinstance(credit.get("artist"), dict):
                artist_id = credit["artist"].get("id")
                break
        if rec_title != title_n and not (rec_title and (title_n in rec_title or rec_title in title_n)):
            continue
        if credit_names and not any(name == artist_n or artist_n in name or name in artist_n for name in credit_names):
            continue
        matches.append((recording.get("score") or 0, recording, artist_id))
    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    _, recording, artist_id = matches[0]
    release_group = None
    releases = recording.get("releases") or []
    for release in releases:
        group = release.get("release-group") if isinstance(release, dict) else None
        if isinstance(group, dict) and group.get("id"):
            release_group = {"id": group["id"], "title": group.get("title"), "type": group.get("primary-type")}
            break
    return {
        "source": "musicbrainz",
        "id": recording.get("id"),
        "title": recording.get("title") or title,
        "artist_id": artist_id,
        "duration_ms": recording.get("length"),
        "release_group": release_group,
        "listeners": 0,
    }


def resolve_mb_artist(name: str) -> dict | None:
    try:
        payload = _musicbrainz_get("artist", {"query": f'artist:"{name}"', "limit": 5})
    except RuntimeError:
        return None
    name_n = _norm(name)
    matches = []
    for artist in payload.get("artists") or []:
        aname = _norm(artist.get("name"))
        alias_names = [_norm(a.get("name")) for a in artist.get("aliases") or [] if isinstance(a, dict)]
        if aname == name_n or name_n in alias_names:
            matches.append((artist.get("score") or 0, artist))
        elif aname and (name_n in aname or aname in name_n):
            matches.append(((artist.get("score") or 0) - 5, artist))
    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    artist = matches[0][1]
    return {"id": artist.get("id"), "name": artist.get("name"), "type": artist.get("type")}


SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS artists (
    rowid INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    sort_name TEXT NOT NULL,
    type TEXT,
    disambiguation TEXT NOT NULL DEFAULT '',
    genres TEXT NOT NULL DEFAULT '[]',
    aliases TEXT NOT NULL DEFAULT '[]',
    folded TEXT NOT NULL DEFAULT '',
    image TEXT,
    listeners INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS albums (
    rowid INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    title_key TEXT NOT NULL,
    artist_id TEXT,
    artist_name TEXT NOT NULL DEFAULT '',
    type TEXT NOT NULL DEFAULT 'Album',
    secondary_types TEXT NOT NULL DEFAULT '[]',
    release_date TEXT,
    cover TEXT,
    folded TEXT NOT NULL DEFAULT '',
    listeners INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tracks (
    rowid INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    title_key TEXT NOT NULL,
    artist_id TEXT,
    artist_name TEXT NOT NULL DEFAULT '',
    album_id TEXT,
    album_title TEXT NOT NULL DEFAULT '',
    cover TEXT,
    duration_ms INTEGER,
    folded TEXT NOT NULL DEFAULT '',
    listeners INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS album_docs (
    id TEXT PRIMARY KEY,
    doc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS artist_docs (
    id TEXT PRIMARY KEY,
    doc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ids (
    key TEXT PRIMARY KEY,
    recording BLOB,
    album BLOB,
    artist BLOB NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS track_sources (
    recording_id TEXT PRIMARY KEY,
    artist TEXT NOT NULL,
    title TEXT NOT NULL,
    album TEXT,
    sources TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS enrichment_cache (
    query_key TEXT PRIMARY KEY,
    resolved INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS album_sources (
    album_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    deezer_album_id INTEGER,
    itunes_collection_id INTEGER,
    track_count INTEGER NOT NULL DEFAULT 0,
    complete INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL
);
"""

SEARCH_TABLES = {
    "artists": ("id", "name", "name_key", "sort_name", "type", "disambiguation", "genres", "aliases", "folded", "image", "listeners"),
    "albums": ("id", "title", "title_key", "artist_id", "artist_name", "type", "secondary_types", "release_date", "cover", "folded", "listeners"),
    "tracks": ("id", "title", "title_key", "artist_id", "artist_name", "album_id", "album_title", "cover", "duration_ms", "folded", "listeners"),
}


def open_db(path: Path | str) -> sqlite3.Connection:
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(db_path), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=30000")
    db.executescript(SCHEMA)
    db.commit()
    return db


def _uuid_blob(value: str | None) -> bytes | None:
    if not value:
        return None
    return bytes.fromhex(str(value).replace("-", ""))


def _upsert_row(db: sqlite3.Connection, table: str, row: dict) -> None:
    cols = SEARCH_TABLES[table]
    existing = db.execute(f"SELECT rowid FROM {table} WHERE id = ?", (row["id"],)).fetchone()
    values = [row.get(col) for col in cols]
    if existing:
        assignments = ", ".join(f"{col} = ?" for col in cols if col != "id")
        db.execute(
            f"UPDATE {table} SET {assignments} WHERE id = ?",
            [row.get(col) for col in cols if col != "id"] + [row["id"]],
        )
    else:
        next_rowid = (db.execute(f"SELECT coalesce(max(rowid), 0) FROM {table}").fetchone()[0] or 0) + 1
        placeholders = ", ".join("?" for _ in range(len(cols) + 1))
        db.execute(f"INSERT INTO {table} (rowid, {', '.join(cols)}) VALUES ({placeholders})", [next_rowid, *values])


def _album_summary(album: dict) -> dict:
    return {
        "id": album["id"],
        "title": album["title"],
        "type": album["type"],
        "secondaryTypes": [],
        "releaseStatuses": ["Official"],
        "firstReleaseDate": album["release_date"],
        "rating": None,
        "cover": album["cover"],
        "trackCount": 1,
        "listeners": 0,
    }


def _build_docs(entry: dict) -> tuple[dict, dict | None]:
    recording_id = entry["recording_id"]
    artist_id = entry["artist_id"]
    artist_name = entry["artist_name"]
    album_id = entry["album_id"]
    album_title = entry["album_title"]
    album_type = entry["album_type"]
    release_date = entry["release_date"]
    cover = entry["cover"]
    duration = entry["duration_ms"]
    label = entry.get("label")
    links = []
    if entry.get("deezer_track_id"):
        links.append({"type": "deezer", "target": f"https://www.deezer.com/track/{entry['deezer_track_id']}"})
    if entry.get("itunes_track_id"):
        links.append({"type": "itunes", "target": f"https://music.apple.com/song/{entry['itunes_track_id']}"})
    release_id = deezer_release_id(entry["deezer_album_id"]) if entry.get("deezer_album_id") else (
        itunes_album_id(entry["itunes_collection_id"]) if entry.get("itunes_collection_id") else album_id
    )
    release_track_id = deezer_track_id(entry["deezer_track_id"]) if entry.get("deezer_track_id") else (
        itunes_recording_id(entry["itunes_track_id"]) if entry.get("itunes_track_id") else recording_id
    )
    album_doc = {
        "id": album_id,
        "title": album_title,
        "artistId": artist_id,
        "artists": [{
            "id": artist_id,
            "name": artist_name,
            "sortName": artist_name,
            "aliases": [],
            "disambiguation": "",
        }],
        "type": album_type,
        "secondaryTypes": [],
        "releaseDate": release_date,
        "genres": [entry["genre"]] if entry.get("genre") else [],
        "aliases": [],
        "overview": "",
        "images": [{"kind": "Cover", "url": cover}] if cover else [],
        "cover": cover,
        "links": links,
        "releases": [{
            "id": release_id,
            "title": album_title,
            "status": "Official",
            "country": [],
            "label": [label] if label else [],
            "media": [{"format": "Digital Media", "name": "", "position": 1}],
            "trackCount": 1,
            "tracks": [{
                "id": release_track_id,
                "recordingId": recording_id,
                "oldRecordingIds": [],
                "title": entry["title"],
                "trackNumber": 1,
                "trackPosition": 1,
                "mediumNumber": 1,
                "durationMs": duration,
                "artistId": artist_id,
            }],
            "releaseDate": release_date,
            "disambiguation": "",
        }],
        "rating": None,
    }
    if entry.get("label"):
        album_doc["releases"][0]["labels"] = [{"id": "", "name": label}]
    artist_doc = None
    if entry["synthetic_artist"]:
        artist_doc = {
            "id": artist_id,
            "name": artist_name,
            "sortName": artist_name,
            "type": None,
            "status": None,
            "disambiguation": "",
            "overview": "",
            "genres": [entry["genre"]] if entry.get("genre") else [],
            "aliases": [],
            "images": [],
            "links": [],
            "rating": None,
            "listeners": 0,
            "albums": [_album_summary({
                "id": album_id,
                "title": album_title,
                "type": album_type,
                "release_date": release_date,
                "cover": cover,
            })],
            "appearsOn": [],
            "topTracks": [{
                "recordingId": recording_id,
                "title": entry["title"],
                "albumId": album_id,
                "durationMs": duration,
                "listeners": 0,
            }],
            "similar": [],
        }
    return album_doc, artist_doc


def enrich_track(artist: str, title: str, album: str | None = None, *, resolve_mb: bool = True) -> dict | None:
    dz = resolve_deezer(artist, title, album)
    it = resolve_itunes(artist, title, album)
    mb_rec = resolve_mb_recording(artist, title) if resolve_mb else None
    mb_artist = resolve_mb_artist(artist) if resolve_mb else None
    if dz is None and it is None and mb_rec is None:
        return None

    display_title = (dz or {}).get("title") or (it or {}).get("title") or (mb_rec or {}).get("title") or title
    display_artist = artist
    if dz and _norm(dz.get("artist")) == _norm(artist):
        display_artist = dz["artist"]
    elif it and _norm(it.get("artist")) == _norm(artist):
        display_artist = it["artist"]
    elif mb_artist:
        display_artist = mb_artist["name"]

    album_title = (dz or {}).get("album") or (it or {}).get("album")
    if not album_title and mb_rec and mb_rec.get("release_group"):
        album_title = mb_rec["release_group"].get("title")
    album_title = album_title or album or display_title
    cover = (dz or {}).get("cover") or (it or {}).get("cover")
    duration = (it or {}).get("duration_ms") or (dz or {}).get("duration_ms") or (mb_rec or {}).get("duration_ms")
    release_date = (dz or {}).get("release_date") or (it or {}).get("release_date")
    genre = (dz or {}).get("genre") or (it or {}).get("genre")
    label = (dz or {}).get("label")

    mb_artist_id = (mb_artist or {}).get("id") or (mb_rec or {}).get("artist_id")
    if mb_rec and mb_rec.get("id"):
        recording_id = mb_rec["id"]
    elif dz:
        recording_id = deezer_recording_id(dz["track_id"])
    else:
        recording_id = itunes_recording_id(it["track_id"])

    if dz and dz.get("album_id"):
        album_id = deezer_album_id(dz["album_id"])
    elif it and it.get("collection_id"):
        album_id = itunes_album_id(it["collection_id"])
    elif mb_rec and mb_rec.get("release_group", {}).get("id"):
        album_id = mb_rec["release_group"]["id"]
    else:
        album_id = recording_id

    if mb_artist_id:
        artist_id = mb_artist_id
        synthetic_artist = False
    elif dz and dz.get("artist_id"):
        artist_id = deezer_artist_id(dz["artist_id"])
        synthetic_artist = True
    elif it and it.get("artist_id"):
        artist_id = itunes_artist_id(it["artist_id"])
        synthetic_artist = True
    else:
        artist_id = recording_id
        synthetic_artist = True

    record_type = str((dz or {}).get("record_type") or "album").lower()
    album_type = "Single" if record_type == "single" else ("EP" if record_type == "ep" else "Album")
    if not dz and it:
        album_type = "Single" if (it.get("track_number") or 1) == 1 else "Album"

    entry = {
        "recording_id": recording_id,
        "title": display_title,
        "artist_id": artist_id,
        "artist_name": display_artist,
        "album_id": album_id,
        "album_title": album_title,
        "album_type": album_type,
        "cover": cover,
        "duration_ms": duration,
        "release_date": release_date,
        "genre": genre,
        "label": label,
        "synthetic_artist": synthetic_artist,
        "sources": [source["source"] for source in (mb_rec, dz, it) if source],
        "isrc": (dz or {}).get("isrc"),
        "deezer_track_id": (dz or {}).get("track_id"),
        "deezer_album_id": (dz or {}).get("album_id"),
        "deezer_artist_id": (dz or {}).get("artist_id"),
        "itunes_track_id": (it or {}).get("track_id"),
        "itunes_collection_id": (it or {}).get("collection_id"),
        "itunes_artist_id": (it or {}).get("artist_id"),
        "mb_recording": mb_rec,
        "has_synthetic_album": bool(dz or it or not (mb_rec and mb_rec.get("release_group"))),
    }
    return entry


def store_entry(db: sqlite3.Connection, entry: dict) -> None:
    album_doc, artist_doc = _build_docs(entry)
    folded = folded_tokens(entry["title"], entry["artist_name"])
    track_row = {
        "id": entry["recording_id"],
        "title": entry["title"],
        "title_key": fold_key(entry["title"]),
        "artist_id": entry["artist_id"],
        "artist_name": entry["artist_name"],
        "album_id": entry["album_id"],
        "album_title": entry["album_title"],
        "cover": entry["cover"],
        "duration_ms": entry["duration_ms"],
        "folded": folded,
        "listeners": 0,
    }
    _upsert_row(db, "tracks", track_row)
    if entry["has_synthetic_album"]:
        album_row = {
            "id": entry["album_id"],
            "title": entry["album_title"],
            "title_key": fold_key(entry["album_title"]),
            "artist_id": entry["artist_id"],
            "artist_name": entry["artist_name"],
            "type": entry["album_type"],
            "secondary_types": "[]",
            "release_date": entry["release_date"],
            "cover": entry["cover"],
            "folded": folded_tokens(entry["album_title"], entry["artist_name"]),
            "listeners": 0,
        }
        _upsert_row(db, "albums", album_row)
        db.execute(
            "INSERT OR REPLACE INTO album_docs (id, doc) VALUES (?, ?)",
            (entry["album_id"], json.dumps(album_doc, separators=(",", ":"), ensure_ascii=False)),
        )
    if entry["synthetic_artist"]:
        artist_row = {
            "id": entry["artist_id"],
            "name": entry["artist_name"],
            "name_key": fold_key(entry["artist_name"]),
            "sort_name": entry["artist_name"],
            "type": None,
            "disambiguation": "",
            "genres": json.dumps([entry["genre"]] if entry.get("genre") else [], separators=(",", ":")),
            "aliases": "[]",
            "folded": folded_tokens(entry["artist_name"]),
            "image": None,
            "listeners": 0,
        }
        _upsert_row(db, "artists", artist_row)
        if artist_doc is not None:
            db.execute(
                "INSERT OR REPLACE INTO artist_docs (id, doc) VALUES (?, ?)",
                (entry["artist_id"], json.dumps(artist_doc, separators=(",", ":"), ensure_ascii=False)),
            )
    recording_blob = _uuid_blob(entry["recording_id"])
    album_blob = _uuid_blob(entry["album_id"])
    artist_blob = _uuid_blob(entry["artist_id"])
    if entry.get("isrc"):
        db.execute(
            "INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)",
            (f"isrc:{entry['isrc']}", recording_blob, album_blob, artist_blob),
        )
    if entry.get("deezer_album_id"):
        db.execute(
            "INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)",
            (f"deezer-album:{entry['deezer_album_id']}", None, album_blob, artist_blob),
        )
    if entry.get("deezer_artist_id"):
        db.execute(
            "INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)",
            (f"deezer-artist:{entry['deezer_artist_id']}", None, None, artist_blob),
        )
    db.execute(
        "INSERT OR REPLACE INTO track_sources (recording_id, artist, title, album, sources, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        (
            entry["recording_id"],
            entry["artist_name"],
            entry["title"],
            entry["album_title"],
            json.dumps({
                "sources": entry["sources"],
                "isrc": entry.get("isrc"),
                "deezer_track_id": entry.get("deezer_track_id"),
                "deezer_album_id": entry.get("deezer_album_id"),
                "itunes_track_id": entry.get("itunes_track_id"),
                "itunes_collection_id": entry.get("itunes_collection_id"),
                "musicbrainz_recording": bool(entry.get("mb_recording")),
            }, ensure_ascii=False),
            int(time.time()),
        ),
    )
    db.commit()


SYNTHETIC_PREFIXES = {
    "aaaaaaaa", "bbbbbbbb", "cccccccc", "dddddddd",
    "eeeeeeee", "ffffffff", "fbfbfbfb", "fafafafa",
}


def _is_synthetic_id(value: str | None) -> bool:
    return bool(isinstance(value, str) and value[:8] in SYNTHETIC_PREFIXES)


def _load_existing_track_maps(db: sqlite3.Connection) -> tuple[dict[int, str], dict[int, str]]:
    deezer_tracks: dict[int, str] = {}
    itunes_tracks: dict[int, str] = {}
    for recording_id, raw in db.execute("SELECT recording_id, sources FROM track_sources"):
        try:
            data = json.loads(raw or "{}")
        except ValueError:
            continue
        for key, target in (("deezer_track_id", deezer_tracks), ("itunes_track_id", itunes_tracks)):
            value = data.get(key)
            if value is None:
                continue
            try:
                numeric = int(value)
            except (TypeError, ValueError):
                continue
            previous = target.get(numeric)
            if previous is None or (_is_synthetic_id(previous) and not _is_synthetic_id(recording_id)):
                target[numeric] = recording_id
    return deezer_tracks, itunes_tracks


def _ensure_artist_row(db: sqlite3.Connection, artist_id: str, name: str, genre: str | None = None) -> None:
    if not artist_id or not name:
        return
    if db.execute("SELECT 1 FROM artists WHERE id = ?", (artist_id,)).fetchone():
        return
    _upsert_row(db, "artists", {
        "id": artist_id,
        "name": name,
        "name_key": fold_key(name),
        "sort_name": name,
        "type": None,
        "disambiguation": "",
        "genres": json.dumps([genre] if genre else [], separators=(",", ":")),
        "aliases": "[]",
        "folded": folded_tokens(name),
        "image": None,
        "listeners": 0,
    })


def _album_summary_from_row(row: sqlite3.Row, track_count: int) -> dict:
    try:
        secondary = json.loads(row["secondary_types"] or "[]")
    except ValueError:
        secondary = []
    return {
        "id": row["id"],
        "title": row["title"],
        "type": row["type"] or "Album",
        "secondaryTypes": secondary,
        "releaseStatuses": ["Official"],
        "firstReleaseDate": row["release_date"],
        "rating": None,
        "cover": row["cover"],
        "trackCount": track_count,
        "listeners": row["listeners"] or 0,
    }


def _rebuild_synthetic_artist_doc(db: sqlite3.Connection, artist_id: str) -> None:
    row = db.execute("SELECT * FROM artists WHERE id = ?", (artist_id,)).fetchone()
    if row is None:
        return
    try:
        genres = json.loads(row["genres"] or "[]")
        aliases = json.loads(row["aliases"] or "[]")
    except ValueError:
        genres, aliases = [], []
    track_counts = dict(db.execute("SELECT album_id, count(*) FROM tracks GROUP BY album_id"))
    album_rows = db.execute(
        "SELECT id, title, type, secondary_types, release_date, cover, listeners FROM albums WHERE artist_id = ? ORDER BY rowid",
        (artist_id,),
    ).fetchall()
    track_rows = db.execute(
        "SELECT id, title, album_id, duration_ms, listeners FROM tracks WHERE artist_id = ? ORDER BY rowid LIMIT 20",
        (artist_id,),
    ).fetchall()
    doc = {
        "id": artist_id,
        "name": row["name"],
        "sortName": row["sort_name"],
        "type": row["type"],
        "status": None,
        "disambiguation": row["disambiguation"],
        "overview": "",
        "genres": genres,
        "aliases": aliases,
        "images": [{"kind": "Poster", "url": row["image"]}] if row["image"] else [],
        "links": [],
        "rating": None,
        "listeners": row["listeners"] or 0,
        "albums": [_album_summary_from_row(album, track_counts.get(album["id"], 0)) for album in album_rows],
        "appearsOn": [],
        "topTracks": [{
            "recordingId": track["id"],
            "title": track["title"],
            "albumId": track["album_id"],
            "durationMs": track["duration_ms"],
            "listeners": track["listeners"] or 0,
        } for track in track_rows],
        "similar": [],
    }
    db.execute(
        "INSERT OR REPLACE INTO artist_docs (id, doc) VALUES (?, ?)",
        (artist_id, json.dumps(doc, separators=(",", ":"), ensure_ascii=False)),
    )


def _store_album(db: sqlite3.Connection, album: dict, matched_entry: dict | None = None) -> dict:
    source = album["source"]
    source_id = int(album["source_id"])
    album_id = album["album_id"]
    album_title = album["title"] or (matched_entry or {}).get("album_title") or "Unknown Album"
    album_type = "Single" if str(album.get("record_type") or "").lower() == "single" else (
        "EP" if str(album.get("record_type") or "").lower() == "ep" else "Album"
    )
    cover = album.get("cover") or (matched_entry or {}).get("cover")
    release_date = album.get("release_date") or (matched_entry or {}).get("release_date")
    genre = album.get("genre") or (matched_entry or {}).get("genre")
    label = album.get("label") or (matched_entry or {}).get("label")
    tracks = [track for track in album.get("tracks") or [] if track.get("track_id")]

    before_ids = {row[0] for row in db.execute("SELECT id FROM tracks")}
    deezer_map, itunes_map = _load_existing_track_maps(db)
    existing_album = db.execute(
        "SELECT id, title, artist_id, artist_name, type, secondary_types, release_date, cover FROM albums WHERE id = ?",
        (album_id,),
    ).fetchone()

    album_artist_name = album.get("artist_name") or (matched_entry or {}).get("artist_name") or album_title
    album_artist_id: str | None = None
    album_artist_synthetic = True
    if existing_album is not None and existing_album["artist_name"] and _norm(existing_album["artist_name"]) == _norm(album_artist_name):
        album_artist_id = existing_album["artist_id"]
        album_artist_name = existing_album["artist_name"]
        album_artist_synthetic = _is_synthetic_id(album_artist_id)
    elif matched_entry and _norm(matched_entry.get("artist_name")) == _norm(album_artist_name):
        album_artist_id = matched_entry["artist_id"]
        album_artist_name = matched_entry["artist_name"]
        album_artist_synthetic = bool(matched_entry.get("synthetic_artist", _is_synthetic_id(album_artist_id)))
    elif source == "deezer" and album.get("artist_id"):
        album_artist_id = deezer_artist_id(album["artist_id"])
        album_artist_synthetic = True
    elif source == "itunes" and album.get("artist_id"):
        album_artist_id = itunes_artist_id(album["artist_id"])
        album_artist_synthetic = True
    else:
        album_artist_id = album_id
        album_artist_synthetic = True

    synthetic_artists: dict[str, str] = {}
    if album_artist_synthetic:
        synthetic_artists[album_artist_id] = album_artist_name
        _ensure_artist_row(db, album_artist_id, album_artist_name, genre)

    track_entries = []
    deezer_artist_keys: dict[int, str] = {}
    if source == "deezer" and album.get("artist_id"):
        deezer_artist_keys[int(album["artist_id"])] = album_artist_id

    for index, track in enumerate(tracks):
        track_id = int(track["track_id"])
        matched = None
        if matched_entry:
            if source == "deezer" and matched_entry.get("deezer_track_id") is not None:
                try:
                    if int(matched_entry["deezer_track_id"]) == track_id:
                        matched = matched_entry
                except (TypeError, ValueError):
                    pass
            if matched is None and source == "itunes" and matched_entry.get("itunes_track_id") is not None:
                try:
                    if int(matched_entry["itunes_track_id"]) == track_id:
                        matched = matched_entry
                except (TypeError, ValueError):
                    pass
            if matched is None:
                expected_recording = deezer_recording_id(track_id) if source == "deezer" else itunes_recording_id(track_id)
                if matched_entry.get("recording_id") == expected_recording:
                    matched = matched_entry

        existing_recording_id = None
        if matched is None:
            existing_recording_id = (deezer_map if source == "deezer" else itunes_map).get(track_id)

        if matched is not None:
            entry = dict(matched)
            entry["album_id"] = album_id
            entry["album_title"] = album_title
            entry["album_type"] = album_type
            entry["release_date"] = release_date or entry.get("release_date")
            entry["genre"] = genre or entry.get("genre")
            entry["label"] = label or entry.get("label")
            entry["cover"] = album.get("cover") or entry.get("cover")
            entry["title"] = track.get("title") or entry.get("title") or ""
            entry["duration_ms"] = entry.get("duration_ms") or track.get("duration_ms")
            entry["synthetic_artist"] = bool(entry.get("synthetic_artist", _is_synthetic_id(entry.get("artist_id"))))
            if source == "deezer":
                entry["deezer_album_id"] = source_id
                entry["deezer_track_id"] = entry.get("deezer_track_id") or track_id
                entry["deezer_artist_id"] = entry.get("deezer_artist_id") or track.get("artist_id")
            elif source == "itunes":
                entry["itunes_collection_id"] = source_id
                entry["itunes_track_id"] = entry.get("itunes_track_id") or track_id
                entry["itunes_artist_id"] = entry.get("itunes_artist_id") or track.get("artist_id")
        elif existing_recording_id is not None:
            existing_row = db.execute(
                "SELECT id, title, artist_id, artist_name, duration_ms FROM tracks WHERE id = ?",
                (existing_recording_id,),
            ).fetchone()
            source_row = db.execute(
                "SELECT sources FROM track_sources WHERE recording_id = ?", (existing_recording_id,)
            ).fetchone()
            try:
                source_data = json.loads(source_row["sources"]) if source_row and source_row["sources"] else {}
            except ValueError:
                source_data = {}
            entry = {
                "recording_id": existing_recording_id,
                "title": existing_row["title"] if existing_row else (track.get("title") or ""),
                "artist_id": existing_row["artist_id"] if existing_row else album_artist_id,
                "artist_name": existing_row["artist_name"] if existing_row else album_artist_name,
                "album_id": album_id,
                "album_title": album_title,
                "album_type": album_type,
                "release_date": release_date,
                "genre": genre,
                "label": label,
                "cover": album.get("cover") or (matched_entry or {}).get("cover"),
                "duration_ms": (existing_row["duration_ms"] if existing_row else None) or track.get("duration_ms"),
                "sources": source_data.get("sources") or [source],
                "isrc": source_data.get("isrc") or track.get("isrc"),
                "deezer_track_id": source_data.get("deezer_track_id") or (track_id if source == "deezer" else None),
                "deezer_album_id": source_data.get("deezer_album_id") or (source_id if source == "deezer" else None),
                "deezer_artist_id": source_data.get("deezer_artist_id") or (track.get("artist_id") if source == "deezer" else None),
                "itunes_track_id": source_data.get("itunes_track_id") or (track_id if source == "itunes" else None),
                "itunes_collection_id": source_data.get("itunes_collection_id") or (source_id if source == "itunes" else None),
                "itunes_artist_id": source_data.get("itunes_artist_id") or (track.get("artist_id") if source == "itunes" else None),
                "mb_recording": source_data.get("musicbrainz_recording"),
            }
            entry["synthetic_artist"] = _is_synthetic_id(entry["artist_id"])
        else:
            track_artist_name = track.get("artist_name") or album_artist_name
            if _norm(track_artist_name) == _norm(album.get("artist_name") or ""):
                artist_id, artist_name, synthetic_artist = album_artist_id, album_artist_name, album_artist_synthetic
            elif source == "deezer" and track.get("artist_id"):
                artist_id = deezer_artist_id(track["artist_id"])
                artist_name = track_artist_name
                synthetic_artist = True
            elif source == "itunes" and track.get("artist_id"):
                artist_id = itunes_artist_id(track["artist_id"])
                artist_name = track_artist_name
                synthetic_artist = True
            else:
                artist_id, artist_name, synthetic_artist = album_artist_id, track_artist_name, album_artist_synthetic
            recording_id = deezer_recording_id(track_id) if source == "deezer" else itunes_recording_id(track_id)
            entry = {
                "recording_id": recording_id,
                "title": track.get("title") or "",
                "artist_id": artist_id,
                "artist_name": artist_name,
                "album_id": album_id,
                "album_title": album_title,
                "album_type": album_type,
                "release_date": release_date,
                "genre": genre,
                "label": label,
                "cover": cover,
                "duration_ms": track.get("duration_ms"),
                "sources": [source],
                "isrc": track.get("isrc"),
                "deezer_track_id": track_id if source == "deezer" else None,
                "deezer_album_id": source_id if source == "deezer" else None,
                "deezer_artist_id": track.get("artist_id") if source == "deezer" else None,
                "itunes_track_id": track_id if source == "itunes" else None,
                "itunes_collection_id": source_id if source == "itunes" else None,
                "itunes_artist_id": track.get("artist_id") if source == "itunes" else None,
                "mb_recording": None,
                "synthetic_artist": synthetic_artist,
            }

        if entry.get("synthetic_artist") or _is_synthetic_id(entry.get("artist_id")):
            synthetic_artists[entry["artist_id"]] = entry["artist_name"]
            _ensure_artist_row(db, entry["artist_id"], entry["artist_name"], genre)

        _upsert_row(db, "tracks", {
            "id": entry["recording_id"],
            "title": entry["title"],
            "title_key": fold_key(entry["title"]),
            "artist_id": entry["artist_id"],
            "artist_name": entry["artist_name"],
            "album_id": album_id,
            "album_title": album_title,
            "cover": entry.get("cover"),
            "duration_ms": entry.get("duration_ms"),
            "folded": folded_tokens(entry["title"], entry["artist_name"]),
            "listeners": 0,
        })
        source_record = {
            "sources": entry.get("sources") or [source],
            "isrc": entry.get("isrc"),
            "deezer_track_id": entry.get("deezer_track_id"),
            "deezer_album_id": entry.get("deezer_album_id"),
            "deezer_artist_id": entry.get("deezer_artist_id"),
            "itunes_track_id": entry.get("itunes_track_id"),
            "itunes_collection_id": entry.get("itunes_collection_id"),
            "itunes_artist_id": entry.get("itunes_artist_id"),
            "musicbrainz_recording": bool(entry.get("mb_recording")),
        }
        db.execute(
            "INSERT OR REPLACE INTO track_sources (recording_id, artist, title, album, sources, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                entry["recording_id"],
                entry["artist_name"],
                entry["title"],
                album_title,
                json.dumps(source_record, separators=(",", ":"), ensure_ascii=False),
                int(time.time()),
            ),
        )
        recording_blob = _uuid_blob(entry["recording_id"])
        album_blob = _uuid_blob(album_id)
        artist_blob = _uuid_blob(entry["artist_id"])
        if entry.get("isrc"):
            db.execute(
                "INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)",
                (f"isrc:{entry['isrc']}", recording_blob, album_blob, artist_blob),
            )
        if source == "deezer" and entry.get("deezer_artist_id") is not None:
            try:
                deezer_artist_keys[int(entry["deezer_artist_id"])] = entry["artist_id"]
            except (TypeError, ValueError):
                pass
        position = int(track.get("track_position") or index + 1)
        disc = int(track.get("disk_number") or 1)
        release_track_id = deezer_track_id(track_id) if source == "deezer" else itunes_recording_id(track_id)
        doc_track = {
            "id": release_track_id,
            "recordingId": entry["recording_id"],
            "oldRecordingIds": [],
            "title": entry["title"],
            "trackNumber": position,
            "trackPosition": position,
            "mediumNumber": disc,
            "durationMs": entry.get("duration_ms"),
            "artistId": entry["artist_id"],
        }
        if entry["artist_id"] != album_artist_id or _norm(entry["artist_name"]) != _norm(album_artist_name):
            doc_track["credits"] = [{"id": entry["artist_id"], "name": entry["artist_name"], "joinPhrase": ""}]
        track_entries.append(doc_track)

    folded_album = folded_tokens(album_title, album_artist_name)
    _upsert_row(db, "albums", {
        "id": album_id,
        "title": album_title,
        "title_key": fold_key(album_title),
        "artist_id": album_artist_id,
        "artist_name": album_artist_name,
        "type": album_type,
        "secondary_types": "[]",
        "release_date": release_date,
        "cover": cover,
        "folded": folded_album,
        "listeners": 0,
    })

    links = []
    if source == "deezer":
        links.append({"type": "deezer", "target": f"https://www.deezer.com/album/{source_id}"})
    else:
        links.append({"type": "itunes", "target": f"https://music.apple.com/album/{source_id}"})
    release_id = deezer_release_id(source_id) if source == "deezer" else itunes_album_id(source_id)
    release = {
        "id": release_id,
        "title": album_title,
        "status": "Official",
        "country": [],
        "label": [label] if label else [],
        "media": [{"format": "Digital Media", "name": "", "position": 1}],
        "trackCount": len(track_entries),
        "tracks": track_entries,
        "releaseDate": release_date,
        "disambiguation": "",
    }
    if label:
        release["labels"] = [{"id": "", "name": label}]
    album_doc = {
        "id": album_id,
        "title": album_title,
        "artistId": album_artist_id,
        "artists": [{
            "id": album_artist_id,
            "name": album_artist_name,
            "sortName": album_artist_name,
            "aliases": [],
            "disambiguation": "",
        }],
        "type": album_type,
        "secondaryTypes": [],
        "releaseDate": release_date,
        "genres": [genre] if genre else [],
        "aliases": [],
        "overview": "",
        "images": [{"kind": "Cover", "url": cover}] if cover else [],
        "cover": cover,
        "links": links,
        "releases": [release],
        "rating": None,
    }
    db.execute(
        "INSERT OR REPLACE INTO album_docs (id, doc) VALUES (?, ?)",
        (album_id, json.dumps(album_doc, separators=(",", ":"), ensure_ascii=False)),
    )
    album_blob = _uuid_blob(album_id)
    if source == "deezer":
        if album.get("artist_id"):
            deezer_artist_keys[int(album["artist_id"])] = album_artist_id
        db.execute(
            "INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)",
            (f"deezer-album:{source_id}", None, album_blob, _uuid_blob(album_artist_id)),
        )
    for deezer_artist_id_value, artist_id in deezer_artist_keys.items():
        db.execute(
            "INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)",
            (f"deezer-artist:{deezer_artist_id_value}", None, None, _uuid_blob(artist_id)),
        )
    expected_tracks = album.get("nb_tracks")
    complete = bool(track_entries) and (not expected_tracks or len(track_entries) >= int(expected_tracks))
    db.execute(
        "INSERT OR REPLACE INTO album_sources (album_id, source, deezer_album_id, itunes_collection_id, track_count, complete, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            album_id,
            source,
            source_id if source == "deezer" else None,
            source_id if source == "itunes" else None,
            len(track_entries),
            1 if complete else 0,
            int(time.time()),
        ),
    )
    for artist_id in synthetic_artists:
        _rebuild_synthetic_artist_doc(db, artist_id)
    db.commit()
    after_ids = {row[0] for row in db.execute("SELECT id FROM tracks")}
    return {
        "album_id": album_id,
        "title": album_title,
        "source": source,
        "source_id": source_id,
        "track_count": len(track_entries),
        "tracks_inserted": len(after_ids - before_ids),
        "complete": complete,
    }


def enrich_album_deezer(db: sqlite3.Connection, album_id: int | str, matched_entry: dict | None = None) -> dict:
    album = resolve_deezer_album(album_id)
    return _store_album(db, album, matched_entry)


def enrich_album_itunes(db: sqlite3.Connection, collection_id: int | str, matched_entry: dict | None = None) -> dict:
    album = resolve_itunes_album(collection_id)
    return _store_album(db, album, matched_entry)


def enrich_album_from_search(db: sqlite3.Connection, query: str, artist: str = "") -> dict | None:
    search_query = f"{query} {artist}".strip()
    for candidate in search_deezer_albums(search_query)[:2]:
        try:
            return enrich_album_deezer(db, candidate["source_id"])
        except Exception:
            continue
    for candidate in search_itunes_albums(search_query)[:2]:
        try:
            return enrich_album_itunes(db, candidate["source_id"])
        except Exception:
            continue
    return None


def backfill_albums(db: sqlite3.Connection, delay: float = 0.5, only: set[str] | None = None, force: bool = False) -> list[dict]:
    tasks: dict[str, tuple[str, int]] = {}
    for row in db.execute("SELECT album_id, source, deezer_album_id, itunes_collection_id FROM album_sources"):
        if row["source"] == "deezer" and row["deezer_album_id"]:
            tasks[row["album_id"]] = ("deezer", int(row["deezer_album_id"]))
        elif row["source"] == "itunes" and row["itunes_collection_id"]:
            tasks[row["album_id"]] = ("itunes", int(row["itunes_collection_id"]))
    album_ids = {row[0] for row in db.execute("SELECT id FROM albums")} | {row[0] for row in db.execute("SELECT id FROM album_docs")}
    for album_id in sorted(album_ids):
        if album_id in tasks:
            continue
        deezer_source_id = deezer_album_source_id(album_id)
        if album_id.startswith("bbbbbbbb-bbbb-bbbb-bbbb-") and deezer_source_id is not None:
            tasks[album_id] = ("deezer", deezer_source_id)
        elif album_id.startswith("fbfbfbfb-fbfb-fbfb-fbfb-fb") and album_id[-10:].isdigit():
            tasks[album_id] = ("itunes", int(album_id[-10:]))
    results: list[dict] = []
    for album_id, (source, source_id) in tasks.items():
        if only and album_id not in only:
            continue
        if not force:
            stored = db.execute("SELECT complete FROM album_sources WHERE album_id = ?", (album_id,)).fetchone()
            if stored is not None and stored["complete"]:
                results.append({"album_id": album_id, "skipped": True})
                continue
        if delay > 0:
            time.sleep(delay)
        try:
            summary = enrich_album_deezer(db, source_id) if source == "deezer" else enrich_album_itunes(db, source_id)
        except Exception as error:
            summary = {"album_id": album_id, "source": source, "source_id": source_id, "error": str(error)}
        results.append(summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    return results


def enrich_into_db(db: sqlite3.Connection, artist: str, title: str, album: str | None = None) -> dict | None:
    entry = enrich_track(artist, title, album)
    if entry is None:
        return None
    summary = None
    try:
        if entry.get("deezer_album_id"):
            summary = enrich_album_deezer(db, entry["deezer_album_id"], matched_entry=entry)
        elif entry.get("itunes_collection_id"):
            summary = enrich_album_itunes(db, entry["itunes_collection_id"], matched_entry=entry)
    except Exception:
        summary = None
    if summary is None:
        store_entry(db, entry)
    entry["album_track_count"] = summary["track_count"] if summary else 1
    return entry


def apply_to_origin_dir(supp_db_path: Path | str, origin_dir: Path | str) -> dict:
    """Upsert supplementary rows/docs/ids into an upstream-built origin seed."""
    supp = sqlite3.connect(str(supp_db_path))
    supp.row_factory = sqlite3.Row
    out_dir = Path(origin_dir)
    counts = {}

    def open_search(name: str):
        path = out_dir / f"{name}.sqlite"
        if not path.exists():
            return None
        db = sqlite3.connect(str(path))
        db.execute("PRAGMA busy_timeout=30000")
        return db

    for kind in ("artists", "albums", "tracks"):
        db = open_search(kind)
        if db is None:
            continue
        cols = SEARCH_TABLES[kind]
        rows = supp.execute(f"SELECT {', '.join(cols)} FROM {kind}").fetchall()
        inserted = 0
        for row in rows:
            values = [row[col] for col in cols]
            existing = db.execute(f"SELECT rowid FROM {kind} WHERE id = ?", (row["id"],)).fetchone()
            if existing:
                assignments = ", ".join(f"{col} = ?" for col in cols if col != "id")
                db.execute(
                    f"UPDATE {kind} SET {assignments} WHERE id = ?",
                    [row[col] for col in cols if col != "id"] + [row["id"]],
                )
            else:
                next_rowid = (db.execute(f"SELECT coalesce(max(rowid), 0) FROM {kind}").fetchone()[0] or 0) + 1
                db.execute(
                    f"INSERT INTO {kind} (rowid, {', '.join(cols)}) VALUES ({', '.join('?' for _ in range(len(cols) + 1))})",
                    [next_rowid, *values],
                )
                inserted += 1
        db.commit()
        db.close()
        counts[kind] = {"rows": len(rows), "inserted": inserted}

    docs_path = out_dir / "docs.sqlite"
    if docs_path.exists():
        docs = sqlite3.connect(str(docs_path))
        docs.execute("PRAGMA busy_timeout=30000")
        docs_rows = 0
        for table, prefix in (("album_docs", "v1/album/"), ("artist_docs", "v1/artist/")):
            for (entity_id, doc_text) in supp.execute(f"SELECT id, doc FROM {table}"):
                body = doc_text.encode("utf-8")
                if len(body) >= 128:
                    import gzip as _gzip
                    compressed = _gzip.compress(body, 6)
                    if len(compressed) < len(body):
                        body, codec = compressed, 1
                    else:
                        codec = 0
                else:
                    codec = 0
                etag = hashlib.sha1(body).hexdigest()
                docs.execute(
                    "INSERT OR REPLACE INTO docs (key, body, codec, etag) VALUES (?, ?, ?, ?)",
                    (f"{prefix}{entity_id}", body, codec, etag),
                )
                docs_rows += 1
        docs.commit()
        docs.close()
        counts["docs"] = docs_rows

    tracks_path = out_dir / "tracks.sqlite"
    if tracks_path.exists() and supp.execute("SELECT 1 FROM sqlite_master WHERE name='ids'").fetchone():
        tracks = sqlite3.connect(str(tracks_path))
        tracks.execute("PRAGMA busy_timeout=30000")
        try:
            ids_rows = supp.execute("SELECT key, recording, album, artist FROM ids").fetchall()
            tracks.executemany(
                "INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)",
                ids_rows,
            )
            tracks.commit()
            counts["ids"] = len(ids_rows)
        finally:
            tracks.close()
    supp.close()
    return counts


def cleanup_entries(
    db: sqlite3.Connection,
    *,
    artist_ids: list[str] | None = None,
    album_ids: list[str] | None = None,
    track_ids: list[str] | None = None,
    artist_names: list[str] | None = None,
    album_titles: list[str] | None = None,
    cache_keys: list[str] | None = None,
    backup_path: Path | str | None = None,
    dry_run: bool = False,
) -> dict:
    explicit_artist_ids = {str(value).strip() for value in (artist_ids or []) if str(value).strip()}
    explicit_album_ids = {str(value).strip() for value in (album_ids or []) if str(value).strip()}
    explicit_track_ids = {str(value).strip() for value in (track_ids or []) if str(value).strip()}
    artist_name_keys = {str(value).strip().lower() for value in (artist_names or []) if str(value).strip()}
    album_title_keys = {str(value).strip().lower() for value in (album_titles or []) if str(value).strip()}
    cache_key_set = {str(value).strip() for value in (cache_keys or []) if str(value).strip()}
    if not (explicit_artist_ids or explicit_album_ids or explicit_track_ids or artist_name_keys or album_title_keys or cache_key_set):
        raise ValueError("at least one cleanup selector is required")
    backup_file = Path(backup_path) if backup_path is not None else None
    if not dry_run and backup_file is not None:
        if backup_file.exists():
            raise FileExistsError(f"backup path already exists: {backup_file}")
        backup_file.parent.mkdir(parents=True, exist_ok=True)
        backup_db = sqlite3.connect(str(backup_file))
        try:
            db.backup(backup_db)
        finally:
            backup_db.close()

    def rows(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        return db.execute(sql, params).fetchall()

    def delete_ids(table: str, ids: set[str], column: str) -> int:
        if not ids:
            return 0
        deleted = 0
        ordered = sorted(ids)
        for start in range(0, len(ordered), 500):
            chunk = ordered[start:start + 500]
            placeholders = ", ".join("?" for _ in chunk)
            cursor = db.execute(f"DELETE FROM {table} WHERE {column} IN ({placeholders})", chunk)
            deleted += cursor.rowcount or 0
        return deleted

    db.execute("BEGIN IMMEDIATE")
    try:
        target_artists = set(explicit_artist_ids)
        for row in rows("SELECT id, name FROM artists"):
            if str(row["name"] or "").strip().lower() in artist_name_keys:
                target_artists.add(str(row["id"]))

        target_albums = set(explicit_album_ids)
        for row in rows("SELECT id, title, artist_id, artist_name FROM albums"):
            if (
                str(row["id"]) in explicit_album_ids
                or str(row["artist_id"] or "") in target_artists
                or str(row["artist_name"] or "").strip().lower() in artist_name_keys
                or str(row["title"] or "").strip().lower() in album_title_keys
            ):
                target_albums.add(str(row["id"]))

        target_tracks = set(explicit_track_ids)
        for row in rows("SELECT id, album_id, artist_id, artist_name FROM tracks"):
            if (
                str(row["id"]) in explicit_track_ids
                or str(row["album_id"] or "") in target_albums
                or str(row["artist_id"] or "") in target_artists
                or str(row["artist_name"] or "").strip().lower() in artist_name_keys
            ):
                target_tracks.add(str(row["id"]))

        summary = {
            "dry_run": dry_run,
            "backup": str(backup_file) if backup_file is not None and not dry_run else None,
            "targets": {
                "artists": sorted(target_artists),
                "albums": sorted(target_albums),
                "tracks": sorted(target_tracks),
            },
            "deleted": {},
        }
        if dry_run:
            summary["deleted"] = {
                "track_sources": len(target_tracks),
                "tracks": len(target_tracks),
                "album_docs": len(target_albums),
                "album_sources": len(target_albums),
                "albums": len(target_albums),
                "artist_docs": len(target_artists),
                "artists": len(target_artists),
                "ids": 0,
                "enrichment_cache": len(cache_key_set),
            }
            db.execute("ROLLBACK")
            return summary

        deleted: dict[str, int] = {}
        deleted["track_sources"] = delete_ids("track_sources", target_tracks, "recording_id")
        deleted["tracks"] = delete_ids("tracks", target_tracks, "id")
        deleted["album_docs"] = delete_ids("album_docs", target_albums, "id")
        deleted["album_sources"] = delete_ids("album_sources", target_albums, "album_id")
        deleted["albums"] = delete_ids("albums", target_albums, "id")
        deleted["artist_docs"] = delete_ids("artist_docs", target_artists, "id")
        deleted["artists"] = delete_ids("artists", target_artists, "id")
        track_blobs = {_uuid_blob(value) for value in target_tracks}
        album_blobs = {_uuid_blob(value) for value in target_albums}
        artist_blobs = {_uuid_blob(value) for value in target_artists}
        stale_keys = []
        for row in rows("SELECT key, recording, album, artist FROM ids"):
            if any(
                blob is not None and blob in blob_set
                for blob, blob_set in (
                    (row["recording"], track_blobs),
                    (row["album"], album_blobs),
                    (row["artist"], artist_blobs),
                )
            ):
                stale_keys.append(row["key"])
        deleted["ids"] = delete_ids("ids", set(stale_keys), "key")
        deleted["enrichment_cache"] = delete_ids("enrichment_cache", cache_key_set, "query_key")
        db.commit()
        summary["deleted"] = deleted
        return summary
    except Exception:
        db.execute("ROLLBACK")
        raise


def _default_db() -> Path:
    env = os.environ.get("SUPPLEMENTARY_DB")
    if env:
        return Path(env)
    data = os.environ.get("DATA_DIR")
    return Path(data) / "supplementary.sqlite" if data else Path(__file__).resolve().parent / "supplementary.sqlite"


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Build supplementary catalogue entries from Deezer and iTunes.")
    parser.add_argument("--db", default=str(_default_db()), help="supplementary SQLite path")
    sub = parser.add_subparsers(dest="command", required=True)

    enrich_cmd = sub.add_parser("enrich", help="enrich one track by artist and title")
    enrich_cmd.add_argument("--artist", required=True)
    enrich_cmd.add_argument("--title", required=True)
    enrich_cmd.add_argument("--album")

    seed_cmd = sub.add_parser("seed", help="enrich a JSON list of {artist,title,album} entries")
    seed_cmd.add_argument("--file", required=True)

    apply_cmd = sub.add_parser("apply", help="upsert supplementary data into an upstream-built origin directory")
    apply_cmd.add_argument("--origin-dir", required=True)

    album_cmd = sub.add_parser("enrich-album", help="store a full album tracklist from Deezer or iTunes")
    album_group = album_cmd.add_mutually_exclusive_group(required=True)
    album_group.add_argument("--deezer-id")
    album_group.add_argument("--itunes-id")

    search_album_cmd = sub.add_parser("search-album", help="search Deezer/iTunes for an album and store its full tracklist")
    search_album_cmd.add_argument("--query", required=True)
    search_album_cmd.add_argument("--artist", default="")

    backfill_cmd = sub.add_parser("backfill", help="re-enrich stored albums to fetch their full tracklists")
    backfill_cmd.add_argument("--delay", type=float, default=float(os.environ.get("BACKFILL_DELAY", "0.5")))
    backfill_cmd.add_argument("--only", help="comma-separated supplementary album IDs")
    backfill_cmd.add_argument("--force", action="store_true")

    cleanup_cmd = sub.add_parser("cleanup", help="backup and transactionally remove supplementary artists, albums, or tracks")
    cleanup_cmd.add_argument("--artist-id", action="append", default=[])
    cleanup_cmd.add_argument("--album-id", action="append", default=[])
    cleanup_cmd.add_argument("--track-id", action="append", default=[])
    cleanup_cmd.add_argument("--artist-name", action="append", default=[])
    cleanup_cmd.add_argument("--album-title", action="append", default=[])
    cleanup_cmd.add_argument("--cache-key", action="append", default=[], help="exact enrichment_cache query_key to remove")
    cleanup_cmd.add_argument("--backup-path", help="snapshot path (default: <db>.pre-cleanup.bak; must not exist)")
    cleanup_cmd.add_argument("--dry-run", action="store_true")

    sub.add_parser("list", help="list supplementary track sources")
    sub.add_parser("list-albums", help="list supplementary albums and track counts")

    args = parser.parse_args()
    db_path = Path(args.db)

    if args.command == "apply":
        counts = apply_to_origin_dir(db_path, args.origin_dir)
        print(json.dumps(counts, indent=2))
        return

    db = open_db(db_path)
    try:
        if args.command == "enrich":
            entry = enrich_into_db(db, args.artist, args.title, args.album)
            if entry is None:
                raise SystemExit(f"no match for {args.artist!r} - {args.title!r}")
            print(json.dumps({
                "recording_id": entry["recording_id"],
                "title": entry["title"],
                "artist": entry["artist_name"],
                "album_id": entry["album_id"],
                "album": entry["album_title"],
                "sources": entry["sources"],
                "isrc": entry["isrc"],
                "deezer_track_id": entry["deezer_track_id"],
                "itunes_track_id": entry["itunes_track_id"],
                "musicbrainz_recording": bool(entry["mb_recording"]),
                "album_track_count": entry.get("album_track_count"),
            }, indent=2))
        elif args.command == "seed":
            items = json.loads(Path(args.file).read_text())
            results = []
            for item in items:
                entry = enrich_into_db(db, item["artist"], item["title"], item.get("album"))
                results.append({
                    "artist": item["artist"],
                    "title": item["title"],
                    "matched": bool(entry),
                    "recording_id": entry["recording_id"] if entry else None,
                    "album_id": entry["album_id"] if entry else None,
                    "sources": entry["sources"] if entry else [],
                    "album_track_count": entry.get("album_track_count") if entry else None,
                })
            print(json.dumps(results, indent=2))
        elif args.command == "enrich-album":
            if args.deezer_id:
                summary = enrich_album_deezer(db, args.deezer_id)
            else:
                summary = enrich_album_itunes(db, args.itunes_id)
            print(json.dumps(summary, indent=2))
        elif args.command == "search-album":
            summary = enrich_album_from_search(db, args.query, args.artist)
            if summary is None:
                raise SystemExit(f"no album match for {args.query!r}")
            print(json.dumps(summary, indent=2))
        elif args.command == "backfill":
            only = {item.strip() for item in args.only.split(",")} if args.only else None
            results = backfill_albums(db, delay=args.delay, only=only, force=args.force)
            print(json.dumps(results, indent=2))
        elif args.command == "cleanup":
            backup_path = args.backup_path
            if not args.dry_run and not backup_path:
                backup_path = f"{db_path}.pre-cleanup.bak"
            summary = cleanup_entries(
                db,
                artist_ids=args.artist_id,
                album_ids=args.album_id,
                track_ids=args.track_id,
                artist_names=args.artist_name,
                album_titles=args.album_title,
                cache_keys=args.cache_key,
                backup_path=backup_path,
                dry_run=args.dry_run,
            )
            print(json.dumps(summary, indent=2))
        elif args.command == "list":
            for row in db.execute("SELECT recording_id, artist, title, album, sources FROM track_sources ORDER BY artist, title"):
                print("\t".join(row))
        elif args.command == "list-albums":
            for row in db.execute("""
                SELECT a.id, a.title, a.artist_name, coalesce(s.source, ''), coalesce(s.track_count, 0),
                       coalesce(s.complete, 0), (SELECT count(*) FROM tracks t WHERE t.album_id = a.id)
                FROM albums a LEFT JOIN album_sources s ON s.album_id = a.id ORDER BY a.title, a.id
            """):
                print("\t".join(str(value) for value in row))
    finally:
        db.close()


if __name__ == "__main__":
    main()
