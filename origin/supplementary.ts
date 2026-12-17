import { createHash } from "node:crypto";
import { existsSync, mkdirSync } from "node:fs";
import { dirname } from "node:path";
import { DatabaseSync, type SQLOutputValue } from "node:sqlite";

export type SupplementaryKind = "artists" | "albums" | "tracks";

export type SupplementaryEntry = {
  recordingId: string;
  title: string;
  artistId: string;
  artistName: string;
  albumId: string;
  albumTitle: string;
  albumType: string;
  cover: string | null;
  durationMs: number | null;
  releaseDate: string | null;
  genre: string | null;
  label: string | null;
  syntheticArtist: boolean;
  hasSyntheticAlbum: boolean;
  sources: string[];
  isrc: string | null;
  deezerTrackId: number | null;
  deezerAlbumId: number | null;
  deezerArtistId: number | null;
  itunesTrackId: number | null;
  itunesCollectionId: number | null;
  itunesArtistId: number | null;
  musicbrainzRecording: boolean;
  ytmusicVideoId?: string | null;
};

export type SearchArtist = {
  id: string;
  name: string;
  sortName: string;
  type: string | null;
  disambiguation: string;
  genres: string[];
  aliases: string[];
  image: string | null;
  listeners: number;
};

export type SearchAlbum = {
  id: string;
  title: string;
  artistId: string | null;
  artistName: string;
  type: string;
  secondaryTypes: string[];
  releaseDate: string | null;
  cover: string | null;
  listeners: number;
};

export type SearchTrack = {
  recordingId: string;
  title: string;
  artistId: string | null;
  artistName: string;
  albumId: string | null;
  albumTitle: string;
  cover: string | null;
  durationMs: number | null;
  listeners: number;
};

const SCHEMA = `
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
`;

function digitId(value: number | string, width: number, label: string): string {
  const number = Number(value);
  if (!Number.isInteger(number) || number < 0 || String(number).length > width) {
    throw new Error(`${label} id ${value} does not fit in ${width} digits`);
  }
  return String(number).padStart(width, "0");
}

export const deezerRecordingId = (trackId: number | string): string =>
  `eeeeeeee-eeee-eeee-eeee-ee${digitId(trackId, 10, "Deezer track")}`;
function deezerWideSuffix(value: number | string, letter: string, label: string): string {
  const text = String(Number(value));
  if (!Number.isInteger(Number(value)) || Number(value) < 0) throw new Error(`${label} id ${value} is invalid`);
  if (text.length <= 9) return letter.repeat(3) + digitId(value, 9, label);
  if (text.length === 10) return letter.repeat(2) + text;
  throw new Error(`${label} id ${value} does not fit in 9 or 10 digits`);
}

export const deezerAlbumId = (albumId: number | string): string =>
  `bbbbbbbb-bbbb-bbbb-bbbb-${deezerWideSuffix(albumId, "b", "Deezer album")}`;
export const deezerArtistId = (artistId: number | string): string =>
  `aaaaaaaa-aaaa-aaaa-aaaa-${deezerWideSuffix(artistId, "a", "Deezer artist")}`;
export const deezerReleaseId = (albumId: number | string): string =>
  `dddddddd-dddd-dddd-dddd-${deezerWideSuffix(albumId, "d", "Deezer album")}`;
export const deezerTrackId = (trackId: number | string): string =>
  `cccccccc-cccc-cccc-cccc-cc${digitId(trackId, 10, "Deezer track")}`;
export const itunesRecordingId = (trackId: number | string): string =>
  `ffffffff-ffff-ffff-ffff-ff${digitId(trackId, 10, "iTunes track")}`;
export const itunesAlbumId = (collectionId: number | string): string =>
  `fbfbfbfb-fbfb-fbfb-fbfb-fb${digitId(collectionId, 10, "iTunes collection")}`;
export const itunesArtistId = (artistId: number | string): string =>
  `fafafafa-fafa-fafa-fafa-fa${digitId(artistId, 10, "iTunes artist")}`;

const YTMUSIC_VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;
const YTMUSIC_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-";

function ytmusicSuffix(videoId: string): string {
  if (!YTMUSIC_VIDEO_ID.test(videoId)) throw new Error(`YouTube Music video id ${videoId} is invalid`);
  let value = 0n;
  for (const character of videoId) {
    value = (value << 6n) | BigInt(YTMUSIC_ALPHABET.indexOf(character));
  }
  return `000${value.toString(16).padStart(17, "0")}`;
}

function ytmusicId(videoId: string, kind: "track" | "album" | "artist"): string {
  const suffix = ytmusicSuffix(videoId);
  const group = kind === "track" ? "9999" : kind === "album" ? "9998" : "9997";
  return `99999999-${group}-${suffix.slice(0, 4)}-${suffix.slice(4, 8)}-${suffix.slice(8, 20)}`;
}

export const ytmusicRecordingId = (videoId: string): string => ytmusicId(videoId, "track");
export const ytmusicAlbumId = (videoId: string): string => ytmusicId(videoId, "album");
export const ytmusicArtistId = (videoId: string): string => ytmusicId(videoId, "artist");

export function normalizeText(text: string | null | undefined): string {
  return (text ?? "")
    .normalize("NFKC")
    .toLowerCase()
    .replace(/&/g, " and ")
    .normalize("NFKD")
    .replace(/\p{Mn}+/gu, "")
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim()
    .replace(/\s+/g, " ");
}

export function foldKey(text: string): string {
  const raw = (text ?? "").trim();
  if (!raw) return "";
  const folded = raw
    .normalize("NFKC")
    .toLowerCase()
    .replace(/&/g, " and ")
    .normalize("NFKD")
    .replace(/\p{Mn}+/gu, "")
    .replace(/[^\p{L}\p{N}]+/gu, "");
  return folded || raw.toLowerCase();
}

export function foldedTokens(...texts: string[]): string {
  const extras: string[] = [];
  const seen = new Set<string>();
  for (const text of texts) {
    if (!text) continue;
    for (const token of text.split(/\s+/)) {
      if (!/[^\p{L}\p{N}\p{Mn}]|_/u.test(token)) continue;
      const compact = token
        .normalize("NFKC")
        .toLowerCase()
        .normalize("NFKD")
        .replace(/\p{Mn}+/gu, "")
        .replace(/[^\p{L}\p{N}]+/gu, "");
      if (compact && !seen.has(compact)) {
        seen.add(compact);
        extras.push(compact);
      }
    }
  }
  return extras.join(" ").slice(0, 400);
}

export function queryTokens(query: string): string[] {
  const normalized = normalizeText(query);
  return normalized ? normalized.split(" ").filter(Boolean) : [];
}

function matchesTokens(haystack: string, tokens: string[]): boolean {
  if (tokens.length === 0) return false;
  const normalized = normalizeText(haystack);
  const words = normalized.split(" ").filter(Boolean);
  const compact = normalized.replace(/ /g, "");
  for (const token of tokens) {
    if (words.some((word) => word.startsWith(token))) continue;
    if (token.length > 2 && compact.includes(token)) continue;
    return false;
  }
  return true;
}

function popScore(listeners: number): number {
  return Math.log10(Math.max(0, listeners) + 1) * 1.5;
}

export function openSupplementaryDb(path: string): DatabaseSync {
  if (path !== ":memory:" && !existsSync(path)) {
    mkdirSync(dirname(path), { recursive: true });
  }
  const db = new DatabaseSync(path);
  db.exec("PRAGMA busy_timeout = 30000");
  db.exec("PRAGMA journal_mode = WAL");
  db.exec(SCHEMA);
  return db;
}

function parseJsonArray(raw: string): string[] {
  try {
    const parsed: unknown = JSON.parse(raw || "[]");
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === "string") : [];
  } catch {
    return [];
  }
}

function str(raw: Record<string, SQLOutputValue>, key: string, fallback = ""): string {
  const value = raw[key];
  return typeof value === "string" ? value : fallback;
}

function num(raw: Record<string, SQLOutputValue>, key: string, fallback = 0): number {
  const value = raw[key];
  if (typeof value === "number") return value;
  if (typeof value === "bigint") return Number(value);
  return fallback;
}

function nullableStr(raw: Record<string, SQLOutputValue>, key: string): string | null {
  const value = raw[key];
  return typeof value === "string" ? value : null;
}

function nullableNum(raw: Record<string, SQLOutputValue>, key: string): number | null {
  const value = raw[key];
  if (typeof value === "number") return value;
  if (typeof value === "bigint") return Number(value);
  return null;
}

export function searchSupplementaryArtists(db: DatabaseSync, query: string, limit: number): SearchArtist[] {
  const tokens = queryTokens(query);
  if (tokens.length === 0) return [];
  const queryKey = foldKey(query);
  const rows = db
    .prepare("SELECT id, name, name_key, sort_name, type, disambiguation, genres, aliases, image, listeners FROM artists")
    .all() as Record<string, SQLOutputValue>[];
  const queryNoThe = queryKey.startsWith("the") ? queryKey.slice(3) : queryKey;
  return rows
    .flatMap((row) => {
      const name = str(row, "name");
      const aliases = parseJsonArray(str(row, "aliases", "[]"));
      if (!matchesTokens(`${name} ${aliases.join(" ")}`, tokens)) return [];
      const nameKey = str(row, "name_key");
      const nameNoThe = nameKey.startsWith("the") ? nameKey.slice(3) : nameKey;
      let tier = 0.5;
      if (nameKey === queryKey || (queryNoThe.length >= 3 && nameNoThe === queryNoThe)) tier = 6;
      else if (aliases.some((alias) => foldKey(alias) === queryKey)) tier = 4.5;
      else if (nameKey.startsWith(queryKey) || matchesTokens(name, tokens)) tier = 3.5;
      else tier = 1.5;
      const item: SearchArtist = {
        id: str(row, "id"),
        name,
        sortName: str(row, "sort_name", name),
        type: nullableStr(row, "type"),
        disambiguation: str(row, "disambiguation"),
        genres: parseJsonArray(str(row, "genres", "[]")),
        aliases,
        image: nullableStr(row, "image"),
        listeners: num(row, "listeners"),
      };
      return [{ score: tier + popScore(item.listeners), item }];
    })
    .sort((a, b) => b.score - a.score || b.item.listeners - a.item.listeners)
    .slice(0, limit)
    .map((entry) => entry.item);
}

export function searchSupplementaryAlbums(db: DatabaseSync, query: string, limit: number, artist = ""): SearchAlbum[] {
  const tokens = queryTokens(query);
  if (tokens.length === 0) return [];
  const artistTokens = artist ? queryTokens(artist) : [];
  const queryKey = foldKey(query);
  const rows = db
    .prepare("SELECT id, title, title_key, artist_id, artist_name, type, secondary_types, release_date, cover, folded, listeners FROM albums")
    .all() as Record<string, SQLOutputValue>[];
  return rows
    .flatMap((row) => {
      const title = str(row, "title");
      const artistName = str(row, "artist_name");
      const folded = str(row, "folded");
      if (!matchesTokens(`${title} ${artistName} ${folded}`, tokens)) return [];
      if (artistTokens.length > 0 && !matchesTokens(`${artistName} ${folded}`, artistTokens)) return [];
      const titleKey = str(row, "title_key");
      let tier = 0.5;
      if (titleKey === queryKey) tier = 4.5;
      else if (titleKey.startsWith(queryKey) || matchesTokens(title, tokens)) tier = 3.5;
      else if (matchesTokens(`${title} ${artistName}`, tokens)) tier = 2.5;
      else tier = 2;
      if (artistTokens.length > 0 && matchesTokens(`${artistName} ${folded}`, artistTokens)) tier += 2.5;
      const secondaryTypes = parseJsonArray(str(row, "secondary_types", "[]"));
      if (secondaryTypes.length === 0) tier += 0.3;
      const item: SearchAlbum = {
        id: str(row, "id"),
        title,
        artistId: nullableStr(row, "artist_id"),
        artistName,
        type: str(row, "type", "Album"),
        secondaryTypes,
        releaseDate: nullableStr(row, "release_date"),
        cover: nullableStr(row, "cover"),
        listeners: num(row, "listeners"),
      };
      return [{ score: tier + popScore(item.listeners), item }];
    })
    .sort((a, b) => b.score - a.score || b.item.listeners - a.item.listeners)
    .slice(0, limit)
    .map((entry) => entry.item);
}

export function searchSupplementaryTracks(db: DatabaseSync, query: string, limit: number, artist = ""): SearchTrack[] {
  const tokens = queryTokens(query);
  if (tokens.length === 0) return [];
  const artistTokens = artist ? queryTokens(artist) : [];
  const queryKey = foldKey(query);
  const rows = db
    .prepare("SELECT id, title, title_key, artist_id, artist_name, album_id, album_title, cover, duration_ms, folded, listeners FROM tracks")
    .all() as Record<string, SQLOutputValue>[];
  return rows
    .flatMap((row) => {
      const title = str(row, "title");
      const artistName = str(row, "artist_name");
      const albumTitle = str(row, "album_title");
      const folded = str(row, "folded");
      if (!matchesTokens(`${title} ${artistName} ${albumTitle} ${folded}`, tokens)) return [];
      if (artistTokens.length > 0 && !matchesTokens(`${artistName} ${folded}`, artistTokens)) return [];
      const titleKey = str(row, "title_key");
      let tier = 0.5;
      if (titleKey === queryKey) tier = 4.5;
      else if (titleKey.startsWith(queryKey) || matchesTokens(title, tokens)) tier = 3.5;
      else if (matchesTokens(`${title} ${artistName}`, tokens)) tier = 2.5;
      else tier = 2;
      if (artistTokens.length > 0 && matchesTokens(`${artistName} ${folded}`, artistTokens)) tier += 2.5;
      const item: SearchTrack = {
        recordingId: str(row, "id"),
        title,
        artistId: nullableStr(row, "artist_id"),
        artistName,
        albumId: nullableStr(row, "album_id"),
        albumTitle,
        cover: nullableStr(row, "cover"),
        durationMs: nullableNum(row, "duration_ms"),
        listeners: num(row, "listeners"),
      };
      return [{ score: tier + popScore(item.listeners), item }];
    })
    .sort((a, b) => b.score - a.score || b.item.listeners - a.item.listeners)
    .slice(0, limit)
    .map((entry) => entry.item);
}

export function hasSupplementaryMatches(db: DatabaseSync, kind: SupplementaryKind, query: string, artist = ""): boolean {
  if (kind === "artists") return searchSupplementaryArtists(db, query, 1).length > 0;
  if (kind === "albums") return searchSupplementaryAlbums(db, query, 1, artist).length > 0;
  return searchSupplementaryTracks(db, query, 1, artist).length > 0;
}

export function getSupplementaryDoc(db: DatabaseSync, kind: "album" | "artist", id: string): string | null {
  const table = kind === "album" ? "album_docs" : "artist_docs";
  const row = db.prepare(`SELECT doc FROM ${table} WHERE id = ?`).get(id) as Record<string, SQLOutputValue> | undefined;
  const doc = row ? row.doc : undefined;
  return typeof doc === "string" ? doc : null;
}

export function mergeSupplementaryArtistDoc(db: DatabaseSync, artistId: string, upstream: Record<string, unknown>): Record<string, unknown> {
  const albums = Array.isArray(upstream.albums) ? [...upstream.albums] : [];
  const topTracks = Array.isArray(upstream.topTracks) ? [...upstream.topTracks] : [];
  const existingAlbumIds = new Set(albums.map((album) => (album && typeof album === "object" ? String((album as Record<string, unknown>).id ?? "") : "")));
  const existingTrackIds = new Set(topTracks.map((track) => (track && typeof track === "object" ? String((track as Record<string, unknown>).recordingId ?? "") : "")));

  const albumRows = db
    .prepare("SELECT id, title, type, secondary_types, release_date, cover, listeners FROM albums WHERE artist_id = ? ORDER BY rowid")
    .all(artistId) as Record<string, SQLOutputValue>[];
  for (const row of albumRows) {
    const id = str(row, "id");
    if (!id || existingAlbumIds.has(id)) continue;
    existingAlbumIds.add(id);
    albums.unshift({
      id,
      title: str(row, "title"),
      type: str(row, "type", "Album"),
      secondaryTypes: parseJsonArray(str(row, "secondary_types", "[]")),
      releaseStatuses: ["Official"],
      firstReleaseDate: nullableStr(row, "release_date"),
      rating: null,
      cover: nullableStr(row, "cover"),
      trackCount: 1,
      listeners: num(row, "listeners"),
    });
  }

  const trackRows = db
    .prepare("SELECT id, title, artist_name, album_id, duration_ms, listeners FROM tracks WHERE artist_id = ? ORDER BY rowid")
    .all(artistId) as Record<string, SQLOutputValue>[];
  for (const row of trackRows) {
    const recordingId = str(row, "id");
    if (!recordingId || existingTrackIds.has(recordingId)) continue;
    existingTrackIds.add(recordingId);
    topTracks.unshift({
      recordingId,
      title: str(row, "title"),
      albumId: nullableStr(row, "album_id"),
      durationMs: nullableNum(row, "duration_ms"),
      listeners: num(row, "listeners"),
    });
  }

  return {
    ...upstream,
    albums,
    topTracks,
  };
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

function blobToUuid(value: SQLOutputValue | undefined): string | null {
  if (!(value instanceof Uint8Array) || value.byteLength !== 16) return null;
  const hex = Buffer.from(value.buffer, value.byteOffset, value.byteLength).toString("hex");
  return hex.replace(/^(.{8})(.{4})(.{4})(.{4})(.{12})$/, "$1-$2-$3-$4-$5");
}

export function lookupSupplementaryIds(db: DatabaseSync, keys: string[]) {
  const allowed = keys.filter((key) => /^(?:isrc:[A-Z0-9]{12}|deezer-(?:album|artist):\d{1,20}|ytmusic-video:[A-Za-z0-9_-]{11})$/.test(key));
  if (allowed.length === 0) return {};
  const placeholders = allowed.map(() => "?").join(", ");
  const rows = db
    .prepare(`SELECT key, recording, album, artist FROM ids WHERE key IN (${placeholders})`)
    .all(...allowed) as Record<string, SQLOutputValue>[];
  return Object.fromEntries(
    rows.map((row) => [
      str(row, "key"),
      {
        recordingId: blobToUuid(row.recording),
        albumId: blobToUuid(row.album),
        artistId: blobToUuid(row.artist),
      },
    ]),
  );
}

function uuidBlob(value: string | null): Uint8Array | null {
  if (!value || !UUID_RE.test(value.toLowerCase())) return null;
  return new Uint8Array(Buffer.from(value.replace(/-/g, ""), "hex"));
}

function albumSummary(entry: SupplementaryEntry) {
  return {
    id: entry.albumId,
    title: entry.albumTitle,
    type: entry.albumType,
    secondaryTypes: [],
    releaseStatuses: ["Official"],
    firstReleaseDate: entry.releaseDate,
    rating: null,
    cover: entry.cover,
    trackCount: 1,
    listeners: 0,
  };
}

export function buildSupplementaryDocs(entry: SupplementaryEntry): { albumDoc: Record<string, unknown>; artistDoc: Record<string, unknown> | null } {
  const links: Array<{ type: string; target: string }> = [];
  if (entry.deezerTrackId) links.push({ type: "deezer", target: `https://www.deezer.com/track/${entry.deezerTrackId}` });
  if (entry.itunesTrackId) links.push({ type: "itunes", target: `https://music.apple.com/song/${entry.itunesTrackId}` });
  if (entry.ytmusicVideoId) links.push({ type: "ytmusic", target: `https://music.youtube.com/watch?v=${entry.ytmusicVideoId}` });
  const releaseId = entry.deezerAlbumId
    ? deezerReleaseId(entry.deezerAlbumId)
    : entry.itunesCollectionId
      ? itunesAlbumId(entry.itunesCollectionId)
      : entry.albumId;
  const releaseTrackId = entry.deezerTrackId
    ? deezerTrackId(entry.deezerTrackId)
    : entry.itunesTrackId
      ? itunesRecordingId(entry.itunesTrackId)
      : entry.recordingId;
  const release: Record<string, unknown> = {
    id: releaseId,
    title: entry.albumTitle,
    status: "Official",
    country: [],
    label: entry.label ? [entry.label] : [],
    media: [{ format: "Digital Media", name: "", position: 1 }],
    trackCount: 1,
    tracks: [
      {
        id: releaseTrackId,
        recordingId: entry.recordingId,
        oldRecordingIds: [],
        title: entry.title,
        trackNumber: 1,
        trackPosition: 1,
        mediumNumber: 1,
        durationMs: entry.durationMs,
        artistId: entry.artistId,
      },
    ],
    releaseDate: entry.releaseDate,
    disambiguation: "",
  };
  if (entry.label) release.labels = [{ id: "", name: entry.label }];
  const albumDoc = {
    id: entry.albumId,
    title: entry.albumTitle,
    artistId: entry.artistId,
    artists: [
      {
        id: entry.artistId,
        name: entry.artistName,
        sortName: entry.artistName,
        aliases: [],
        disambiguation: "",
      },
    ],
    type: entry.albumType,
    secondaryTypes: [],
    releaseDate: entry.releaseDate,
    genres: entry.genre ? [entry.genre] : [],
    aliases: [],
    overview: "",
    images: entry.cover ? [{ kind: "Cover", url: entry.cover }] : [],
    cover: entry.cover,
    links,
    releases: [release],
    rating: null,
  };
  const artistDoc = entry.syntheticArtist
    ? {
        id: entry.artistId,
        name: entry.artistName,
        sortName: entry.artistName,
        type: null,
        status: null,
        disambiguation: "",
        overview: "",
        genres: entry.genre ? [entry.genre] : [],
        aliases: [],
        images: [],
        links: [],
        rating: null,
        listeners: 0,
        albums: [albumSummary(entry)],
        appearsOn: [],
        topTracks: [
          {
            recordingId: entry.recordingId,
            title: entry.title,
            albumId: entry.albumId,
            durationMs: entry.durationMs,
            listeners: 0,
          },
        ],
        similar: [],
      }
    : null;
  return { albumDoc, artistDoc };
}

const TABLE_COLUMNS: Record<SupplementaryKind, string[]> = {
  artists: ["id", "name", "name_key", "sort_name", "type", "disambiguation", "genres", "aliases", "folded", "image", "listeners"],
  albums: ["id", "title", "title_key", "artist_id", "artist_name", "type", "secondary_types", "release_date", "cover", "folded", "listeners"],
  tracks: ["id", "title", "title_key", "artist_id", "artist_name", "album_id", "album_title", "cover", "duration_ms", "folded", "listeners"],
};

function upsertRow(db: DatabaseSync, kind: SupplementaryKind, row: Record<string, unknown>): void {
  const columns = TABLE_COLUMNS[kind];
  const existing = db.prepare(`SELECT rowid FROM ${kind} WHERE id = ?`).get(String(row.id)) as Record<string, SQLOutputValue> | undefined;
  const values = columns.map((column) => (row[column] === undefined ? null : row[column]) as SQLOutputValue);
  if (existing) {
    const assignments = columns.filter((column) => column !== "id").map((column) => `${column} = ?`).join(", ");
    db.prepare(`UPDATE ${kind} SET ${assignments} WHERE id = ?`).run(
      ...columns.filter((column) => column !== "id").map((column) => (row[column] === undefined ? null : row[column]) as SQLOutputValue),
      String(row.id),
    );
    return;
  }
  const maxRow = db.prepare(`SELECT coalesce(max(rowid), 0) AS max FROM ${kind}`).get() as Record<string, SQLOutputValue>;
  const nextRowId = num(maxRow, "max") + 1;
  db.prepare(`INSERT INTO ${kind} (rowid, ${columns.join(", ")}) VALUES (${["?", ...columns.map(() => "?")].join(", ")})`).run(
    nextRowId,
    ...values,
  );
}

export function storeSupplementaryEntry(db: DatabaseSync, entry: SupplementaryEntry): void {
  const { albumDoc, artistDoc } = buildSupplementaryDocs(entry);
  upsertRow(db, "tracks", {
    id: entry.recordingId,
    title: entry.title,
    title_key: foldKey(entry.title),
    artist_id: entry.artistId,
    artist_name: entry.artistName,
    album_id: entry.albumId,
    album_title: entry.albumTitle,
    cover: entry.cover,
    duration_ms: entry.durationMs,
    folded: foldedTokens(entry.title, entry.artistName),
    listeners: 0,
  });
  if (entry.hasSyntheticAlbum) {
    upsertRow(db, "albums", {
      id: entry.albumId,
      title: entry.albumTitle,
      title_key: foldKey(entry.albumTitle),
      artist_id: entry.artistId,
      artist_name: entry.artistName,
      type: entry.albumType,
      secondary_types: "[]",
      release_date: entry.releaseDate,
      cover: entry.cover,
      folded: foldedTokens(entry.albumTitle, entry.artistName),
      listeners: 0,
    });
    db.prepare("INSERT OR REPLACE INTO album_docs (id, doc) VALUES (?, ?)").run(entry.albumId, JSON.stringify(albumDoc));
  }
  if (entry.syntheticArtist) {
    upsertRow(db, "artists", {
      id: entry.artistId,
      name: entry.artistName,
      name_key: foldKey(entry.artistName),
      sort_name: entry.artistName,
      type: null,
      disambiguation: "",
      genres: JSON.stringify(entry.genre ? [entry.genre] : []),
      aliases: "[]",
      folded: foldedTokens(entry.artistName),
      image: null,
      listeners: 0,
    });
    if (artistDoc) db.prepare("INSERT OR REPLACE INTO artist_docs (id, doc) VALUES (?, ?)").run(entry.artistId, JSON.stringify(artistDoc));
  }
  const recordingBlob = uuidBlob(entry.recordingId);
  const albumBlob = uuidBlob(entry.albumId);
  const artistBlob = uuidBlob(entry.artistId);
  if (entry.isrc) {
    db.prepare("INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)").run(
      `isrc:${entry.isrc}`,
      recordingBlob,
      albumBlob,
      artistBlob,
    );
  }
  if (entry.deezerAlbumId) {
    db.prepare("INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)").run(
      `deezer-album:${entry.deezerAlbumId}`,
      null,
      albumBlob,
      artistBlob,
    );
  }
  if (entry.deezerArtistId) {
    db.prepare("INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)").run(
      `deezer-artist:${entry.deezerArtistId}`,
      null,
      null,
      artistBlob,
    );
  }
  if (entry.ytmusicVideoId) {
    db.prepare("INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)").run(
      `ytmusic-video:${entry.ytmusicVideoId}`,
      recordingBlob,
      albumBlob,
      artistBlob,
    );
  }
  db.prepare(
    "INSERT OR REPLACE INTO track_sources (recording_id, artist, title, album, sources, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
  ).run(
    entry.recordingId,
    entry.artistName,
    entry.title,
    entry.albumTitle,
    JSON.stringify({
      sources: entry.sources,
      isrc: entry.isrc,
      deezer_track_id: entry.deezerTrackId,
      deezer_album_id: entry.deezerAlbumId,
      itunes_track_id: entry.itunesTrackId,
      itunes_collection_id: entry.itunesCollectionId,
      musicbrainz_recording: entry.musicbrainzRecording,
      ytmusic_video_id: entry.ytmusicVideoId ?? null,
    }),
    Math.floor(Date.now() / 1000),
  );
}

export type AlbumTrackInput = {
  trackId: number;
  title: string;
  artistId: number | null;
  artistName: string;
  durationMs: number | null;
  isrc: string | null;
  trackPosition: number;
  diskNumber: number;
  cover?: string | null;
};

export type ResolvedAlbum = {
  source: "deezer" | "itunes";
  sourceId: number;
  albumId: string;
  title: string;
  artistId: number | null;
  artistName: string;
  recordType: string;
  releaseDate: string | null;
  label: string | null;
  upc: string | null;
  cover: string | null;
  genre: string | null;
  nbTracks: number | null;
  tracks: AlbumTrackInput[];
};

export type AlbumStoreSummary = {
  albumId: string;
  title: string;
  source: "deezer" | "itunes";
  sourceId: number;
  trackCount: number;
  tracksInserted: number;
  complete: boolean;
};

type StoredTrackPlan = {
  recordingId: string;
  title: string;
  artistId: string;
  artistName: string;
  cover: string | null;
  durationMs: number | null;
  sources: string[];
  isrc: string | null;
  deezerTrackId: number | null;
  deezerAlbumId: number | null;
  deezerArtistId: number | null;
  itunesTrackId: number | null;
  itunesCollectionId: number | null;
  itunesArtistId: number | null;
  musicbrainzRecording: boolean;
  syntheticArtist: boolean;
};

const SYNTHETIC_PREFIXES = new Set([
  "aaaaaaaa",
  "bbbbbbbb",
  "cccccccc",
  "dddddddd",
  "eeeeeeee",
  "ffffffff",
  "fbfbfbfb",
  "fafafafa",
]);

function isSyntheticId(value: string | null | undefined): boolean {
  return Boolean(value && SYNTHETIC_PREFIXES.has(value.slice(0, 8)));
}

function loadExistingTrackMaps(db: DatabaseSync): { deezer: Map<number, string>; itunes: Map<number, string> } {
  const deezer = new Map<number, string>();
  const itunes = new Map<number, string>();
  const rows = db.prepare("SELECT recording_id, sources FROM track_sources").all() as Record<string, SQLOutputValue>[];
  for (const row of rows) {
    let data: Record<string, unknown> = {};
    try {
      data = JSON.parse(str(row, "sources", "{}")) as Record<string, unknown>;
    } catch {
      continue;
    }
    const recordingId = str(row, "recording_id");
    for (const [key, target] of [
      ["deezer_track_id", deezer],
      ["itunes_track_id", itunes],
    ] as const) {
      const value = data[key];
      if (value === null || value === undefined) continue;
      const numeric = Number(value);
      if (Number.isFinite(numeric) && recordingId) {
        const previous = target.get(numeric);
        if (!previous || (isSyntheticId(previous) && !isSyntheticId(recordingId))) target.set(numeric, recordingId);
      }
    }
  }
  return { deezer, itunes };
}

function ensureArtistRow(db: DatabaseSync, artistId: string, name: string, genre: string | null): void {
  if (!artistId || !name) return;
  if (db.prepare("SELECT 1 AS ok FROM artists WHERE id = ?").get(artistId)) return;
  upsertRow(db, "artists", {
    id: artistId,
    name,
    name_key: foldKey(name),
    sort_name: name,
    type: null,
    disambiguation: "",
    genres: JSON.stringify(genre ? [genre] : []),
    aliases: "[]",
    folded: foldedTokens(name),
    image: null,
    listeners: 0,
  });
}

function rebuildSyntheticArtistDoc(db: DatabaseSync, artistId: string): void {
  const row = db.prepare("SELECT * FROM artists WHERE id = ?").get(artistId) as Record<string, SQLOutputValue> | undefined;
  if (!row) return;
  let genres: string[] = [];
  let aliases: string[] = [];
  try {
    const parsedGenres: unknown = JSON.parse(str(row, "genres", "[]"));
    if (Array.isArray(parsedGenres)) genres = parsedGenres.filter((item): item is string => typeof item === "string");
    const parsedAliases: unknown = JSON.parse(str(row, "aliases", "[]"));
    if (Array.isArray(parsedAliases)) aliases = parsedAliases.filter((item): item is string => typeof item === "string");
  } catch {
    genres = [];
    aliases = [];
  }
  const trackCountRows = db.prepare("SELECT album_id, count(*) AS n FROM tracks GROUP BY album_id").all() as Record<string, SQLOutputValue>[];
  const trackCounts = new Map(trackCountRows.map((item) => [str(item, "album_id"), num(item, "n")]));
  const albumRows = db
    .prepare("SELECT id, title, type, secondary_types, release_date, cover, listeners FROM albums WHERE artist_id = ? ORDER BY rowid")
    .all(artistId) as Record<string, SQLOutputValue>[];
  const trackRows = db
    .prepare("SELECT id, title, album_id, duration_ms, listeners FROM tracks WHERE artist_id = ? ORDER BY rowid LIMIT 20")
    .all(artistId) as Record<string, SQLOutputValue>[];
  const doc = {
    id: artistId,
    name: str(row, "name"),
    sortName: str(row, "sort_name", str(row, "name")),
    type: nullableStr(row, "type"),
    status: null,
    disambiguation: str(row, "disambiguation"),
    overview: "",
    genres,
    aliases,
    images: nullableStr(row, "image") ? [{ kind: "Poster", url: nullableStr(row, "image") }] : [],
    links: [],
    rating: null,
    listeners: num(row, "listeners"),
    albums: albumRows.map((album) => ({
      id: str(album, "id"),
      title: str(album, "title"),
      type: str(album, "type", "Album"),
      secondaryTypes: parseJsonArray(str(album, "secondary_types", "[]")),
      releaseStatuses: ["Official"],
      firstReleaseDate: nullableStr(album, "release_date"),
      rating: null,
      cover: nullableStr(album, "cover"),
      trackCount: trackCounts.get(str(album, "id")) ?? 0,
      listeners: num(album, "listeners"),
    })),
    appearsOn: [],
    topTracks: trackRows.map((track) => ({
      recordingId: str(track, "id"),
      title: str(track, "title"),
      albumId: nullableStr(track, "album_id"),
      durationMs: nullableNum(track, "duration_ms"),
      listeners: num(track, "listeners"),
    })),
    similar: [],
  };
  db.prepare("INSERT OR REPLACE INTO artist_docs (id, doc) VALUES (?, ?)").run(artistId, JSON.stringify(doc));
}

export function storeSupplementaryAlbum(
  db: DatabaseSync,
  album: ResolvedAlbum,
  matchedEntry: SupplementaryEntry | null = null,
): AlbumStoreSummary {
  const source = album.source;
  const sourceId = album.sourceId;
  const albumId = album.albumId;
  const albumTitle = album.title || matchedEntry?.albumTitle || "Unknown Album";
  const recordType = (album.recordType || "album").toLowerCase();
  const albumType = recordType === "single" ? "Single" : recordType === "ep" ? "EP" : "Album";
  const cover = album.cover || matchedEntry?.cover || null;
  const releaseDate = album.releaseDate || matchedEntry?.releaseDate || null;
  const genre = album.genre || matchedEntry?.genre || null;
  const label = album.label || matchedEntry?.label || null;
  const tracks = album.tracks.filter((track) => track && track.trackId);

  const beforeIds = new Set(
    (db.prepare("SELECT id FROM tracks").all() as Record<string, SQLOutputValue>[]).map((row) => str(row, "id")),
  );
  const maps = loadExistingTrackMaps(db);
  const existingAlbum = db
    .prepare("SELECT id, title, artist_id, artist_name, type, secondary_types, release_date, cover FROM albums WHERE id = ?")
    .get(albumId) as Record<string, SQLOutputValue> | undefined;

  let albumArtistName = album.artistName || matchedEntry?.artistName || albumTitle;
  let albumArtistId: string;
  let albumArtistSynthetic: boolean;
  if (existingAlbum && str(existingAlbum, "artist_name") && normalizeText(str(existingAlbum, "artist_name")) === normalizeText(albumArtistName)) {
    albumArtistId = str(existingAlbum, "artist_id");
    albumArtistName = str(existingAlbum, "artist_name");
    albumArtistSynthetic = isSyntheticId(albumArtistId);
  } else if (matchedEntry && normalizeText(matchedEntry.artistName) === normalizeText(albumArtistName)) {
    albumArtistId = matchedEntry.artistId;
    albumArtistName = matchedEntry.artistName;
    albumArtistSynthetic = matchedEntry.syntheticArtist ?? isSyntheticId(albumArtistId);
  } else if (source === "deezer" && album.artistId) {
    albumArtistId = deezerArtistId(album.artistId);
    albumArtistSynthetic = true;
  } else if (source === "itunes" && album.artistId) {
    albumArtistId = itunesArtistId(album.artistId);
    albumArtistSynthetic = true;
  } else {
    albumArtistId = albumId;
    albumArtistSynthetic = true;
  }

  const syntheticArtists = new Map<string, string>();
  if (albumArtistSynthetic) {
    syntheticArtists.set(albumArtistId, albumArtistName);
    ensureArtistRow(db, albumArtistId, albumArtistName, genre);
  }
  const deezerArtistKeys = new Map<number, string>();
  if (source === "deezer" && album.artistId) deezerArtistKeys.set(album.artistId, albumArtistId);

  const docTracks: Array<Record<string, unknown>> = [];

  tracks.forEach((track, index) => {
    let matched: SupplementaryEntry | null = null;
    if (matchedEntry) {
      if (source === "deezer" && matchedEntry.deezerTrackId !== null && matchedEntry.deezerTrackId === track.trackId) matched = matchedEntry;
      else if (source === "itunes" && matchedEntry.itunesTrackId !== null && matchedEntry.itunesTrackId === track.trackId) matched = matchedEntry;
      else {
        const expectedRecording = source === "deezer" ? deezerRecordingId(track.trackId) : itunesRecordingId(track.trackId);
        if (matchedEntry.recordingId === expectedRecording) matched = matchedEntry;
      }
    }
    const existingRecordingId = matched ? undefined : (source === "deezer" ? maps.deezer : maps.itunes).get(track.trackId);

    let plan: StoredTrackPlan;
    if (matched) {
      plan = {
        recordingId: matched.recordingId,
        title: track.title || matched.title,
        artistId: matched.artistId,
        artistName: matched.artistName,
        cover: album.cover || matched.cover || null,
        durationMs: matched.durationMs ?? track.durationMs ?? null,
        sources: matched.sources,
        isrc: matched.isrc,
        deezerTrackId: source === "deezer" ? (matched.deezerTrackId ?? track.trackId) : matched.deezerTrackId,
        deezerAlbumId: source === "deezer" ? sourceId : matched.deezerAlbumId,
        deezerArtistId: source === "deezer" ? (matched.deezerArtistId ?? track.artistId) : matched.deezerArtistId,
        itunesTrackId: source === "itunes" ? (matched.itunesTrackId ?? track.trackId) : matched.itunesTrackId,
        itunesCollectionId: source === "itunes" ? sourceId : matched.itunesCollectionId,
        itunesArtistId: source === "itunes" ? (matched.itunesArtistId ?? track.artistId) : matched.itunesArtistId,
        musicbrainzRecording: matched.musicbrainzRecording,
        syntheticArtist: matched.syntheticArtist ?? isSyntheticId(matched.artistId),
      };
    } else if (existingRecordingId) {
      const existingRow = db
        .prepare("SELECT id, title, artist_id, artist_name, duration_ms FROM tracks WHERE id = ?")
        .get(existingRecordingId) as Record<string, SQLOutputValue> | undefined;
      const sourceRow = db.prepare("SELECT sources FROM track_sources WHERE recording_id = ?").get(existingRecordingId) as
        | Record<string, SQLOutputValue>
        | undefined;
      let sourceData: Record<string, unknown> = {};
      try {
        sourceData = sourceRow ? (JSON.parse(str(sourceRow, "sources", "{}")) as Record<string, unknown>) : {};
      } catch {
        sourceData = {};
      }
      const artistId = existingRow ? str(existingRow, "artist_id") : albumArtistId;
      plan = {
        recordingId: existingRecordingId,
        title: existingRow ? str(existingRow, "title") : track.title,
        artistId,
        artistName: existingRow ? str(existingRow, "artist_name") : track.artistName,
        cover: album.cover || matchedEntry?.cover || null,
        durationMs: (existingRow ? nullableNum(existingRow, "duration_ms") : null) ?? track.durationMs ?? null,
        sources: Array.isArray(sourceData.sources) ? (sourceData.sources as string[]) : [source],
        isrc: typeof sourceData.isrc === "string" ? sourceData.isrc : track.isrc,
        deezerTrackId: sourceData.deezer_track_id ? Number(sourceData.deezer_track_id) : source === "deezer" ? track.trackId : null,
        deezerAlbumId: sourceData.deezer_album_id ? Number(sourceData.deezer_album_id) : source === "deezer" ? sourceId : null,
        deezerArtistId:
          sourceData.deezer_artist_id !== undefined && sourceData.deezer_artist_id !== null
            ? Number(sourceData.deezer_artist_id)
            : source === "deezer"
              ? track.artistId
              : null,
        itunesTrackId: sourceData.itunes_track_id ? Number(sourceData.itunes_track_id) : source === "itunes" ? track.trackId : null,
        itunesCollectionId:
          sourceData.itunes_collection_id ? Number(sourceData.itunes_collection_id) : source === "itunes" ? sourceId : null,
        itunesArtistId:
          sourceData.itunes_artist_id !== undefined && sourceData.itunes_artist_id !== null
            ? Number(sourceData.itunes_artist_id)
            : source === "itunes"
              ? track.artistId
              : null,
        musicbrainzRecording: sourceData.musicbrainz_recording === true,
        syntheticArtist: isSyntheticId(artistId),
      };
    } else {
      const trackArtistName = track.artistName || albumArtistName;
      let artistId: string;
      let artistName: string;
      let syntheticArtist: boolean;
      if (normalizeText(trackArtistName) === normalizeText(album.artistName || "")) {
        artistId = albumArtistId;
        artistName = albumArtistName;
        syntheticArtist = albumArtistSynthetic;
      } else if (source === "deezer" && track.artistId) {
        artistId = deezerArtistId(track.artistId);
        artistName = trackArtistName;
        syntheticArtist = true;
      } else if (source === "itunes" && track.artistId) {
        artistId = itunesArtistId(track.artistId);
        artistName = trackArtistName;
        syntheticArtist = true;
      } else {
        artistId = albumArtistId;
        artistName = trackArtistName;
        syntheticArtist = albumArtistSynthetic;
      }
      const recordingId = source === "deezer" ? deezerRecordingId(track.trackId) : itunesRecordingId(track.trackId);
      plan = {
        recordingId,
        title: track.title,
        artistId,
        artistName,
        cover,
        durationMs: track.durationMs,
        sources: [source],
        isrc: track.isrc,
        deezerTrackId: source === "deezer" ? track.trackId : null,
        deezerAlbumId: source === "deezer" ? sourceId : null,
        deezerArtistId: source === "deezer" ? track.artistId : null,
        itunesTrackId: source === "itunes" ? track.trackId : null,
        itunesCollectionId: source === "itunes" ? sourceId : null,
        itunesArtistId: source === "itunes" ? track.artistId : null,
        musicbrainzRecording: false,
        syntheticArtist,
      };
    }

    if (plan.syntheticArtist || isSyntheticId(plan.artistId)) {
      syntheticArtists.set(plan.artistId, plan.artistName);
      ensureArtistRow(db, plan.artistId, plan.artistName, genre);
    }
    upsertRow(db, "tracks", {
      id: plan.recordingId,
      title: plan.title,
      title_key: foldKey(plan.title),
      artist_id: plan.artistId,
      artist_name: plan.artistName,
      album_id: albumId,
      album_title: albumTitle,
      cover: plan.cover,
      duration_ms: plan.durationMs,
      folded: foldedTokens(plan.title, plan.artistName),
      listeners: 0,
    });
    db.prepare(
      "INSERT OR REPLACE INTO track_sources (recording_id, artist, title, album, sources, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
    ).run(
      plan.recordingId,
      plan.artistName,
      plan.title,
      albumTitle,
      JSON.stringify({
        sources: plan.sources,
        isrc: plan.isrc,
        deezer_track_id: plan.deezerTrackId,
        deezer_album_id: plan.deezerAlbumId,
        deezer_artist_id: plan.deezerArtistId,
        itunes_track_id: plan.itunesTrackId,
        itunes_collection_id: plan.itunesCollectionId,
        itunes_artist_id: plan.itunesArtistId,
        musicbrainz_recording: plan.musicbrainzRecording,
      }),
      Math.floor(Date.now() / 1000),
    );
    const recordingBlob = uuidBlob(plan.recordingId);
    const albumBlob = uuidBlob(albumId);
    const artistBlob = uuidBlob(plan.artistId);
    if (plan.isrc) {
      db.prepare("INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)").run(
        `isrc:${plan.isrc}`,
        recordingBlob,
        albumBlob,
        artistBlob,
      );
    }
    if (source === "deezer" && plan.deezerArtistId !== null && plan.deezerArtistId !== undefined) {
      deezerArtistKeys.set(plan.deezerArtistId, plan.artistId);
    }
    const position = track.trackPosition || index + 1;
    const disc = track.diskNumber || 1;
    const releaseTrackId = source === "deezer" ? deezerTrackId(track.trackId) : itunesRecordingId(track.trackId);
    const docTrack: Record<string, unknown> = {
      id: releaseTrackId,
      recordingId: plan.recordingId,
      oldRecordingIds: [],
      title: plan.title,
      trackNumber: position,
      trackPosition: position,
      mediumNumber: disc,
      durationMs: plan.durationMs,
      artistId: plan.artistId,
    };
    if (plan.artistId !== albumArtistId || normalizeText(plan.artistName) !== normalizeText(albumArtistName)) {
      docTrack.credits = [{ id: plan.artistId, name: plan.artistName, joinPhrase: "" }];
    }
    docTracks.push(docTrack);
  });

  upsertRow(db, "albums", {
    id: albumId,
    title: albumTitle,
    title_key: foldKey(albumTitle),
    artist_id: albumArtistId,
    artist_name: albumArtistName,
    type: albumType,
    secondary_types: "[]",
    release_date: releaseDate,
    cover,
    folded: foldedTokens(albumTitle, albumArtistName),
    listeners: 0,
  });

  const links = [
    source === "deezer"
      ? { type: "deezer", target: `https://www.deezer.com/album/${sourceId}` }
      : { type: "itunes", target: `https://music.apple.com/album/${sourceId}` },
  ];
  const releaseId = source === "deezer" ? deezerReleaseId(sourceId) : itunesAlbumId(sourceId);
  const release: Record<string, unknown> = {
    id: releaseId,
    title: albumTitle,
    status: "Official",
    country: [],
    label: label ? [label] : [],
    media: [{ format: "Digital Media", name: "", position: 1 }],
    trackCount: docTracks.length,
    tracks: docTracks,
    releaseDate,
    disambiguation: "",
  };
  if (label) release.labels = [{ id: "", name: label }];
  const albumDoc = {
    id: albumId,
    title: albumTitle,
    artistId: albumArtistId,
    artists: [{ id: albumArtistId, name: albumArtistName, sortName: albumArtistName, aliases: [], disambiguation: "" }],
    type: albumType,
    secondaryTypes: [],
    releaseDate,
    genres: genre ? [genre] : [],
    aliases: [],
    overview: "",
    images: cover ? [{ kind: "Cover", url: cover }] : [],
    cover,
    links,
    releases: [release],
    rating: null,
  };
  db.prepare("INSERT OR REPLACE INTO album_docs (id, doc) VALUES (?, ?)").run(albumId, JSON.stringify(albumDoc));
  if (source === "deezer") {
    if (album.artistId) deezerArtistKeys.set(album.artistId, albumArtistId);
    db.prepare("INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)").run(
      `deezer-album:${sourceId}`,
      null,
      uuidBlob(albumId),
      uuidBlob(albumArtistId),
    );
  }
  for (const [deezerArtistSourceId, artistId] of deezerArtistKeys) {
    db.prepare("INSERT OR REPLACE INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)").run(
      `deezer-artist:${deezerArtistSourceId}`,
      null,
      null,
      uuidBlob(artistId),
    );
  }
  const complete = docTracks.length > 0 && (!album.nbTracks || docTracks.length >= album.nbTracks);
  db.prepare(
    "INSERT OR REPLACE INTO album_sources (album_id, source, deezer_album_id, itunes_collection_id, track_count, complete, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
  ).run(
    albumId,
    source,
    source === "deezer" ? sourceId : null,
    source === "itunes" ? sourceId : null,
    docTracks.length,
    complete ? 1 : 0,
    Math.floor(Date.now() / 1000),
  );
  for (const artistId of syntheticArtists.keys()) rebuildSyntheticArtistDoc(db, artistId);
  const afterIds = new Set(
    (db.prepare("SELECT id FROM tracks").all() as Record<string, SQLOutputValue>[]).map((row) => str(row, "id")),
  );
  let tracksInserted = 0;
  for (const id of afterIds) if (!beforeIds.has(id)) tracksInserted += 1;
  return {
    albumId,
    title: albumTitle,
    source,
    sourceId,
    trackCount: docTracks.length,
    tracksInserted,
    complete,
  };
}

export function cacheGet(db: DatabaseSync, key: string): boolean | null {
  const row = db.prepare("SELECT resolved, expires_at FROM enrichment_cache WHERE query_key = ?").get(key) as
    | Record<string, SQLOutputValue>
    | undefined;
  if (!row) return null;
  if (num(row, "expires_at") <= Math.floor(Date.now() / 1000)) return null;
  return num(row, "resolved") === 1;
}

export function cacheSet(db: DatabaseSync, key: string, resolved: boolean, ttlSeconds: number): void {
  db.prepare("INSERT OR REPLACE INTO enrichment_cache (query_key, resolved, expires_at) VALUES (?, ?, ?)").run(
    key,
    resolved ? 1 : 0,
    Math.floor(Date.now() / 1000) + ttlSeconds,
  );
}

export function checksum(value: string): string {
  return createHash("sha1").update(value).digest("hex");
}
