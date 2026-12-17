import type { DatabaseSync } from "node:sqlite";
import {
  cacheGet,
  cacheSet,
  deezerAlbumId,
  deezerArtistId,
  deezerRecordingId,
  hasSupplementaryMatches,
  itunesAlbumId,
  itunesArtistId,
  itunesRecordingId,
  normalizeText,
  queryTokens,
  storeSupplementaryAlbum,
  storeSupplementaryEntry,
  type AlbumTrackInput,
  type ResolvedAlbum,
  type SupplementaryEntry,
  type SupplementaryKind,
  ytmusicAlbumId,
  ytmusicArtistId,
  ytmusicRecordingId,
} from "./supplementary.ts";

const DEEZER_API = "https://api.deezer.com";
const ITUNES_API = "https://itunes.apple.com/search";
const MUSICBRAINZ_API = "https://musicbrainz.org/ws/2";
const YTMUSIC_API = "https://music.youtube.com/youtubei/v1";
const YTMUSIC_CLIENT_NAME = "WEB_REMIX";
const YTMUSIC_CLIENT_VERSION = process.env.YTMUSIC_CLIENT_VERSION || "1.20241127.01.00";
const YTMUSIC_LANG = process.env.YTMUSIC_LANG || "en";
const YTMUSIC_REGION = process.env.YTMUSIC_REGION || "US";
const YTMUSIC_SONGS_PARAMS = "EgWKAQIIAWoMEAkQAxAEEAUQChAQ";
const YTMUSIC_ENABLED = process.env.YTMUSIC_FALLBACK_ENABLED !== "0";
const USER_AGENT = process.env.SUPPLEMENTARY_UA || "AurralBrainzFork/0.1 (https://github.com/raheel-temp-gh/aurralbrainz)";
const YTMUSIC_UA =
  process.env.YTMUSIC_USER_AGENT ||
  "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36";
const REQUEST_TIMEOUT_MS = Number.parseInt(process.env.FALLBACK_TIMEOUT_MS || "6000", 10);
const POLITE_DELAY_MS = Number.parseInt(process.env.API_MIN_INTERVAL_MS || "150", 10);
const MAX_CANDIDATES = 2;
let lastMbCall = 0;
let lastRequestAt = 0;

async function requestJson(url: string, tries = 2): Promise<unknown> {
  let lastError: unknown = null;
  for (let attempt = 0; attempt < tries; attempt += 1) {
    const wait = POLITE_DELAY_MS - (Date.now() - lastRequestAt);
    if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
    lastRequestAt = Date.now();
    try {
      const response = await fetch(url, {
        headers: { "User-Agent": USER_AGENT, Accept: "application/json" },
        signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      });
      if (response.status === 404 || response.status === 400) return null;
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return await response.json();
    } catch (error) {
      lastError = error;
      if (attempt + 1 < tries) await new Promise((resolve) => setTimeout(resolve, 300 * (attempt + 1)));
    }
  }
  throw lastError instanceof Error ? lastError : new Error(`request failed: ${url}`);
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : {};
}

function asString(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function asNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string" && value.trim() && Number.isFinite(Number(value))) return Number(value);
  return null;
}

function scoreCandidate(
  candidateTitle: string,
  candidateArtist: string,
  title: string,
  artist: string,
  album: string | null,
  candidateAlbum: string | null,
): { score: number; ok: boolean } {
  const titleN = normalizeText(title);
  const artistN = normalizeText(artist);
  const ct = normalizeText(candidateTitle);
  const ca = normalizeText(candidateArtist);
  let score = 0;
  let titleOk = false;
  let artistOk = false;
  if (ct === titleN) {
    score += 12;
    titleOk = true;
  } else if (ct && titleN && (titleN.includes(ct) || ct.includes(titleN))) {
    score += 6;
    titleOk = true;
  }
  if (ca === artistN) {
    score += 12;
    artistOk = true;
  } else if (ca && artistN && (artistN.includes(ca) || ca.includes(artistN))) {
    score += 6;
    artistOk = true;
  }
  if (album && candidateAlbum) {
    const an = normalizeText(album);
    const can = normalizeText(candidateAlbum);
    if (an === can) score += 3;
    else if (an && (can.includes(an) || an.includes(can))) score += 1;
  }
  return { score, ok: titleOk && artistOk };
}

function bestCandidate(
  items: Record<string, unknown>[],
  title: string,
  artist: string,
  album: string | null,
  titleKey: string,
  artistKey: string,
  albumKey?: string,
): Record<string, unknown> | null {
  let best: { score: number; index: number; item: Record<string, unknown> } | null = null;
  items.slice(0, 25).forEach((item, index) => {
    const albumObj = asRecord(item.album);
    const candidateTitle = asString(item[titleKey]);
    const candidateArtist = asString(item[artistKey]) || asString(asRecord(item[artistKey]).name);
    const candidateAlbum = albumKey ? asString(item[albumKey]) : asString(albumObj.title);
    const { score, ok } = scoreCandidate(candidateTitle, candidateArtist, title, artist, album, candidateAlbum);
    if (!ok) return;
    if (!best || score > best.score || (score === best.score && index < best.index)) {
      best = { score, index, item };
    }
  });
  return best ? (best as { score: number; index: number; item: Record<string, unknown> }).item : null;
}

export type DeezerTrack = {
  trackId: number;
  title: string;
  artist: string;
  artistId: number | null;
  albumId: number | null;
  album: string;
  albumTitle: string;
  recordType: string;
  durationMs: number | null;
  isrc: string | null;
  cover: string | null;
  releaseDate: string | null;
  label: string | null;
  upc: string | null;
  genre: string | null;
  trackNumber: number;
};

export async function resolveDeezer(artist: string, title: string, album: string | null = null): Promise<DeezerTrack | null> {
  const queries = [`track:"${title}" artist:"${artist}"`, `${artist} ${title}`];
  if (album) queries.push(`track:"${title}" artist:"${artist}" album:"${album}"`);
  let candidate: Record<string, unknown> | null = null;
  for (const query of queries) {
    let payload: Record<string, unknown>;
    try {
      payload = asRecord(await requestJson(`${DEEZER_API}/search?${new URLSearchParams({ q: query, limit: "25" })}`));
    } catch {
      continue;
    }
    const data = Array.isArray(payload.data) ? (payload.data as Record<string, unknown>[]) : [];
    candidate = bestCandidate(data, title, artist, album, "title", "artist");
    if (candidate) break;
  }
  if (!candidate) return null;
  const trackId = asNumber(candidate.id);
  if (!trackId) return null;
  let detail = candidate;
  try {
    detail = asRecord(await requestJson(`${DEEZER_API}/track/${trackId}`));
  } catch {
    detail = candidate;
  }
  const detailArtist = asRecord(detail.artist);
  const artistObj = Object.keys(detailArtist).length > 0 ? detailArtist : asRecord(candidate.artist);
  const candidateAlbum = asRecord(candidate.album);
  const detailAlbum = asRecord(detail.album);
  const albumObj = Object.keys(detailAlbum).length > 0 ? detailAlbum : candidateAlbum;
  const albumId = asNumber(albumObj.id);
  let albumDetail: Record<string, unknown> = {};
  if (albumId) {
    try {
      albumDetail = asRecord(await requestJson(`${DEEZER_API}/album/${albumId}`));
    } catch {
      albumDetail = {};
    }
  }
  const genresObj = asRecord(albumDetail.genres);
  const genres = Array.isArray(genresObj.data) ? (genresObj.data as Record<string, unknown>[]) : [];
  const cover =
    asString(albumDetail.cover_xl) ||
    asString(albumObj.cover_xl) ||
    asString(albumObj.cover_big) ||
    asString(albumObj.cover_medium) ||
    asString(albumObj.cover) ||
    null;
  const artistName = asString(artistObj.name) || artist;
  const albumTitle = asString(albumDetail.title) || asString(albumObj.title) || album || title;
  const durationSeconds = asNumber(detail.duration) ?? asNumber(candidate.duration);
  return {
    trackId,
    title: asString(detail.title) || asString(detail.title_short) || asString(candidate.title) || title,
    artist: artistName,
    artistId: asNumber(artistObj.id),
    albumId,
    album: albumTitle,
    albumTitle,
    recordType: asString(albumDetail.record_type) || "album",
    durationMs: durationSeconds ? durationSeconds * 1000 : null,
    isrc: asString(detail.isrc) || null,
    cover,
    releaseDate: asString(albumDetail.release_date) || asString(albumObj.release_date) || null,
    label: asString(albumDetail.label) || null,
    upc: asString(albumDetail.upc) || null,
    genre: genres.length > 0 ? asString(genres[0].name) || null : null,
    trackNumber: asNumber(detail.track_position) ?? 1,
  };
}

export type ITunesTrack = {
  trackId: number;
  title: string;
  artist: string;
  artistId: number | null;
  collectionId: number | null;
  album: string;
  durationMs: number | null;
  cover: string | null;
  releaseDate: string | null;
  genre: string | null;
  trackNumber: number;
};

export async function resolveItunes(artist: string, title: string, album: string | null = null): Promise<ITunesTrack | null> {
  const terms = [`${artist} ${title}`];
  if (album) terms.push(`${artist} ${title} ${album}`);
  let candidate: Record<string, unknown> | null = null;
  for (const term of terms) {
    let payload: Record<string, unknown>;
    try {
      payload = asRecord(await requestJson(`${ITUNES_API}?${new URLSearchParams({ term, entity: "song", limit: "25" })}`));
    } catch {
      continue;
    }
    const results = Array.isArray(payload.results) ? (payload.results as Record<string, unknown>[]) : [];
    candidate = bestCandidate(results, title, artist, album, "trackName", "artistName", "collectionName");
    if (candidate) break;
  }
  if (!candidate) return null;
  const trackId = asNumber(candidate.trackId);
  if (!trackId) return null;
  const cover = asString(candidate.artworkUrl100).replace("100x100bb", "600x600bb") || null;
  return {
    trackId,
    title: asString(candidate.trackName) || title,
    artist: asString(candidate.artistName) || artist,
    artistId: asNumber(candidate.artistId),
    collectionId: asNumber(candidate.collectionId),
    album: asString(candidate.collectionName) || album || title,
    durationMs: asNumber(candidate.trackTimeMillis),
    cover,
    releaseDate: asString(candidate.releaseDate).slice(0, 10) || null,
    genre: asString(candidate.primaryGenreName) || null,
    trackNumber: asNumber(candidate.trackNumber) ?? 1,
  };
}

async function musicbrainzGet(path: string, params: Record<string, string>): Promise<Record<string, unknown> | null> {
  const wait = 1050 - (Date.now() - lastMbCall);
  if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
  try {
    const query = new URLSearchParams({ fmt: "json", ...params });
    return asRecord(await requestJson(`${MUSICBRAINZ_API}/${path}?${query}`, 4));
  } catch {
    return null;
  } finally {
    lastMbCall = Date.now();
  }
}

function queryMatchesText(text: string, query: string): boolean {
  const tokens = queryTokens(query);
  if (tokens.length === 0) return false;
  const normalized = normalizeText(text);
  const words = normalized.split(" ").filter(Boolean);
  const compact = words.join("");
  for (const token of tokens) {
    if (words.some((word) => word.startsWith(token))) continue;
    if (token.length > 2 && compact.includes(token)) continue;
    return false;
  }
  return true;
}

function scoreAlbumMatch(title: string, artist: string, query: string): number {
  const titleN = normalizeText(title);
  const artistN = normalizeText(artist);
  const queryN = normalizeText(query);
  let score = 0;
  if (titleN === queryN) score += 20;
  else if (titleN && queryN.startsWith(titleN)) score += 12;
  else if (titleN && queryN.includes(titleN)) score += 10;
  else if (titleN.startsWith(queryN)) score += 10;
  else if (queryN && titleN.includes(queryN)) score += 6;
  if (artistN && queryN && queryN.includes(artistN)) score += 4;
  return score;
}

export async function resolveDeezerAlbum(albumId: number | string): Promise<ResolvedAlbum> {
  const album = asRecord(await requestJson(`${DEEZER_API}/album/${albumId}`));
  let rawTracks: Record<string, unknown>[] = [];
  try {
    let nextUrl: string | null = `${DEEZER_API}/album/${albumId}/tracks?limit=100`;
    for (let page = 0; page < 10 && nextUrl; page += 1) {
      const payload = asRecord(await requestJson(nextUrl));
      const data = Array.isArray(payload.data) ? (payload.data as Record<string, unknown>[]) : [];
      rawTracks.push(...data);
      nextUrl = asString(payload.next) || null;
      if (data.length === 0) break;
    }
  } catch {
    rawTracks = [];
  }
  if (rawTracks.length === 0) {
    const embedded = asRecord(album.tracks);
    rawTracks = Array.isArray(embedded.data) ? (embedded.data as Record<string, unknown>[]) : [];
  }
  const artist = asRecord(album.artist);
  const albumArtistId = asNumber(artist.id);
  const albumArtistName = asString(artist.name);
  const genresObj = asRecord(album.genres);
  const genres = Array.isArray(genresObj.data) ? (genresObj.data as Record<string, unknown>[]) : [];
  const cover =
    asString(album.cover_xl) || asString(album.cover_big) || asString(album.cover_medium) || asString(album.cover) || null;
  const tracks: AlbumTrackInput[] = [];
  rawTracks.forEach((item, index) => {
    const trackId = asNumber(item.id);
    if (!trackId) return;
    const trackArtist = Object.keys(asRecord(item.artist)).length > 0 ? asRecord(item.artist) : artist;
    tracks.push({
      trackId,
      title: asString(item.title) || asString(item.title_short),
      artistId: asNumber(trackArtist.id),
      artistName: asString(trackArtist.name) || albumArtistName,
      durationMs: (asNumber(item.duration) ?? 0) * 1000 || null,
      isrc: asString(item.isrc) || null,
      trackPosition: asNumber(item.track_position) ?? index + 1,
      diskNumber: asNumber(item.disk_number) ?? 1,
    });
  });
  const recordType = asString(album.record_type) || "album";
  return {
    source: "deezer",
    sourceId: Number(albumId),
    albumId: deezerAlbumId(albumId),
    title: asString(album.title),
    artistId: albumArtistId,
    artistName: albumArtistName,
    recordType,
    releaseDate: asString(album.release_date) || null,
    label: asString(album.label) || null,
    upc: asString(album.upc) || null,
    cover,
    genre: genres.length > 0 ? asString(genres[0].name) || null : null,
    nbTracks: asNumber(album.nb_tracks),
    tracks,
  };
}

export async function resolveItunesAlbum(collectionId: number | string): Promise<ResolvedAlbum> {
  const payload = asRecord(
    await requestJson(`${ITUNES_API.replace("/search", "/lookup")}?${new URLSearchParams({ id: String(collectionId), entity: "song", limit: "200" })}`),
  );
  const results = Array.isArray(payload.results) ? (payload.results as Record<string, unknown>[]) : [];
  const collection = results.find((item) => asString(item.wrapperType) === "collection") || results[0];
  if (!collection) throw new Error(`iTunes album ${collectionId} not found`);
  const songs = results.filter((item) => asString(item.wrapperType) === "track");
  const artwork = asString(collection.artworkUrl100).replace("100x100bb", "600x600bb") || null;
  const tracks: AlbumTrackInput[] = [];
  songs.forEach((song, index) => {
    const trackId = asNumber(song.trackId);
    if (!trackId) return;
    const songArtwork = asString(song.artworkUrl100).replace("100x100bb", "600x600bb") || artwork;
    tracks.push({
      trackId,
      title: asString(song.trackName),
      artistId: asNumber(song.artistId),
      artistName: asString(song.artistName) || asString(collection.artistName),
      durationMs: asNumber(song.trackTimeMillis),
      isrc: null,
      trackPosition: asNumber(song.trackNumber) ?? index + 1,
      diskNumber: asNumber(song.discNumber) ?? 1,
      cover: songArtwork || null,
    });
  });
  return {
    source: "itunes",
    sourceId: Number(collectionId),
    albumId: itunesAlbumId(collectionId),
    title: asString(collection.collectionName),
    artistId: asNumber(collection.artistId),
    artistName: asString(collection.artistName),
    recordType: "album",
    releaseDate: asString(collection.releaseDate).slice(0, 10) || null,
    label: null,
    upc: null,
    cover: artwork,
    genre: asString(collection.primaryGenreName) || null,
    nbTracks: asNumber(collection.trackCount) ?? tracks.length,
    tracks,
  };
}

export type AlbumCandidate = {
  source: "deezer" | "itunes";
  sourceId: number;
  albumId: string;
  title: string;
  artistName: string;
  nbTracks: number | null;
  score: number;
};

export async function searchDeezerAlbums(query: string, limit = 50): Promise<AlbumCandidate[]> {
  let payload: Record<string, unknown>;
  try {
    payload = asRecord(await requestJson(`${DEEZER_API}/search/album?${new URLSearchParams({ q: query, limit: String(limit) })}`));
  } catch {
    return [];
  }
  const data = Array.isArray(payload.data) ? (payload.data as Record<string, unknown>[]) : [];
  const results: AlbumCandidate[] = [];
  for (const item of data) {
    const sourceId = asNumber(item.id);
    if (!sourceId) continue;
    const artist = asRecord(item.artist);
    const title = asString(item.title);
    const artistName = asString(artist.name);
    if (!queryMatchesText(`${title} ${artistName}`, query)) continue;
    results.push({
      source: "deezer",
      sourceId,
      albumId: deezerAlbumId(sourceId),
      title,
      artistName,
      nbTracks: asNumber(item.nb_tracks),
      score: scoreAlbumMatch(title, artistName, query),
    });
  }
  results.sort((a, b) => b.score - a.score || (b.nbTracks ?? 0) - (a.nbTracks ?? 0) || a.sourceId - b.sourceId);
  return results;
}

export async function searchItunesAlbums(query: string, limit = 25): Promise<AlbumCandidate[]> {
  let payload: Record<string, unknown>;
  try {
    payload = asRecord(await requestJson(`${ITUNES_API}?${new URLSearchParams({ term: query, entity: "album", limit: String(limit) })}`));
  } catch {
    return [];
  }
  const results = Array.isArray(payload.results) ? (payload.results as Record<string, unknown>[]) : [];
  const candidates: AlbumCandidate[] = [];
  for (const item of results) {
    const sourceId = asNumber(item.collectionId);
    if (!sourceId) continue;
    const title = asString(item.collectionName);
    const artistName = asString(item.artistName);
    if (!queryMatchesText(`${title} ${artistName}`, query)) continue;
    candidates.push({
      source: "itunes",
      sourceId,
      albumId: itunesAlbumId(sourceId),
      title,
      artistName,
      nbTracks: asNumber(item.trackCount),
      score: scoreAlbumMatch(title, artistName, query),
    });
  }
  candidates.sort((a, b) => b.score - a.score || (b.nbTracks ?? 0) - (a.nbTracks ?? 0) || a.sourceId - b.sourceId);
  return candidates;
}

export type MbRecording = {
  id: string;
  title: string;
  artistId: string | null;
  durationMs: number | null;
  releaseGroup: { id: string; title: string } | null;
};

export async function resolveMbRecording(artist: string, title: string): Promise<MbRecording | null> {
  const payload = await musicbrainzGet("recording", { query: `recording:"${title}" AND artist:"${artist}"`, limit: "5" });
  if (!payload) return null;
  const recordings = Array.isArray(payload.recordings) ? (payload.recordings as Record<string, unknown>[]) : [];
  const titleN = normalizeText(title);
  const artistN = normalizeText(artist);
  const matches: Array<{ score: number; recording: Record<string, unknown>; artistId: string | null }> = [];
  for (const recording of recordings) {
    const recTitle = normalizeText(asString(recording.title));
    const credits = Array.isArray(recording["artist-credit"]) ? (recording["artist-credit"] as Record<string, unknown>[]) : [];
    const names = credits.map((credit) => normalizeText(asString(credit.name))).filter(Boolean);
    const artistId = credits
      .map((credit) => asRecord(credit.artist).id)
      .find((value): value is string => typeof value === "string") ?? null;
    const titleOk = recTitle === titleN || (recTitle && titleN && (titleN.includes(recTitle) || recTitle.includes(titleN)));
    if (!titleOk) continue;
    if (names.length > 0 && !names.some((name) => name === artistN || name.includes(artistN) || artistN.includes(name))) continue;
    matches.push({ score: asNumber(recording.score) ?? 0, recording, artistId });
  }
  if (matches.length === 0) return null;
  matches.sort((a, b) => b.score - a.score);
  const best = matches[0];
  const releases = Array.isArray(best.recording.releases) ? (best.recording.releases as Record<string, unknown>[]) : [];
  let releaseGroup: MbRecording["releaseGroup"] = null;
  for (const release of releases) {
    const group = asRecord(release["release-group"]);
    const id = asString(group.id);
    if (id) {
      releaseGroup = { id, title: asString(group.title) || title };
      break;
    }
  }
  return {
    id: asString(best.recording.id),
    title: asString(best.recording.title) || title,
    artistId: best.artistId,
    durationMs: asNumber(best.recording.length),
    releaseGroup,
  };
}

export async function resolveMbArtist(name: string): Promise<{ id: string; name: string } | null> {
  const payload = await musicbrainzGet("artist", { query: `artist:"${name}"`, limit: "5" });
  if (!payload) return null;
  const artists = Array.isArray(payload.artists) ? (payload.artists as Record<string, unknown>[]) : [];
  const nameN = normalizeText(name);
  const matches: Array<{ score: number; artist: Record<string, unknown> }> = [];
  for (const artist of artists) {
    const aname = normalizeText(asString(artist.name));
    const aliases = Array.isArray(artist.aliases)
      ? (artist.aliases as Record<string, unknown>[]).map((alias) => normalizeText(asString(alias.name)))
      : [];
    const score = asNumber(artist.score) ?? 0;
    if (aname === nameN || aliases.includes(nameN)) matches.push({ score, artist });
    else if (aname && (aname.includes(nameN) || nameN.includes(aname))) matches.push({ score: score - 5, artist });
  }
  if (matches.length === 0) return null;
  matches.sort((a, b) => b.score - a.score);
  const artist = matches[0].artist;
  return { id: asString(artist.id), name: asString(artist.name) || name };
}

export type YtmusicTrack = {
  videoId: string;
  title: string;
  artist: string;
  album: string;
  durationMs: number | null;
  cover: string | null;
};

const YTMUSIC_VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;

function parseYtmusicDuration(text: string): number | null {
  const match = /^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})$/.exec(text.trim());
  if (!match) return null;
  const hours = Number(match[1] || 0);
  const minutes = Number(match[2]);
  const seconds = Number(match[3]);
  if (minutes > 59 || seconds > 59) return null;
  return ((hours * 60 + minutes) * 60 + seconds) * 1000;
}

function collectYtmusicRenderers(node: unknown, output: Record<string, unknown>[]): void {
  if (Array.isArray(node)) {
    for (const item of node) collectYtmusicRenderers(item, output);
    return;
  }
  if (!node || typeof node !== "object") return;
  const record = node as Record<string, unknown>;
  const renderer = asRecord(record.musicResponsiveListItemRenderer);
  if (Object.keys(renderer).length > 0) output.push(renderer);
  for (const value of Object.values(record)) collectYtmusicRenderers(value, output);
}

function ytmusicColumnText(renderer: Record<string, unknown>, index: number): string {
  const columns = Array.isArray(renderer.flexColumns) ? (renderer.flexColumns as Record<string, unknown>[]) : [];
  const column = asRecord(columns[index]);
  const wrap = asRecord(column.musicResponsiveListItemFlexColumnRenderer);
  const text = asRecord(wrap.text);
  const runs = Array.isArray(text.runs) ? (text.runs as Record<string, unknown>[]) : [];
  return runs.map((run) => asString(run.text)).join("").trim();
}

function findYtmusicVideoId(node: unknown): string | null {
  if (Array.isArray(node)) {
    for (const item of node) {
      const found = findYtmusicVideoId(item);
      if (found) return found;
    }
    return null;
  }
  if (!node || typeof node !== "object") return null;
  const record = node as Record<string, unknown>;
  const direct = asString(record.videoId);
  if (YTMUSIC_VIDEO_ID.test(direct)) return direct;
  const endpoint = asRecord(record.watchEndpoint);
  const watchId = asString(endpoint.videoId);
  if (YTMUSIC_VIDEO_ID.test(watchId)) return watchId;
  for (const value of Object.values(record)) {
    const found = findYtmusicVideoId(value);
    if (found) return found;
  }
  return null;
}

function ytmusicThumbnail(node: Record<string, unknown>): string | null {
  let best: { url: string; width: number } | null = null;
  const visit = (value: unknown): void => {
    if (Array.isArray(value)) {
      for (const item of value) visit(item);
      return;
    }
    if (!value || typeof value !== "object") return;
    const record = value as Record<string, unknown>;
    if (typeof record.url === "string" && record.url) {
      const width = typeof record.width === "number" ? record.width : 0;
      if (!best || width >= best.width) best = { url: record.url, width };
    }
    for (const nested of Object.values(record)) visit(nested);
  };
  const thumbnail = asRecord(node.thumbnail);
  if (Object.keys(thumbnail).length > 0) visit(thumbnail);
  return best ? (best as { url: string; width: number }).url : null;
}

export function parseYtmusicSongs(payload: unknown): YtmusicTrack[] {
  const renderers: Record<string, unknown>[] = [];
  collectYtmusicRenderers(asRecord(payload).contents, renderers);
  const results: YtmusicTrack[] = [];
  const seen = new Set<string>();
  for (const renderer of renderers) {
    const title = ytmusicColumnText(renderer, 0);
    const subtitle = ytmusicColumnText(renderer, 1);
    const playlist = asRecord(renderer.playlistItemData);
    const videoId = asString(playlist.videoId) || findYtmusicVideoId(renderer) || "";
    if (!title || !subtitle || !YTMUSIC_VIDEO_ID.test(videoId) || seen.has(videoId)) continue;
    const parts = subtitle
      .split(/\s*•\s*/)
      .map((part) => part.trim())
      .filter(Boolean);
    if (parts.length < 2) continue;
    const durationMs = parseYtmusicDuration(parts[parts.length - 1]);
    const metadata = durationMs === null ? parts : parts.slice(0, -1);
    const artist = metadata[0] || "";
    const album = metadata.slice(1).join(" • ");
    if (!artist) continue;
    seen.add(videoId);
    results.push({
      videoId,
      title,
      artist,
      album,
      durationMs,
      cover: ytmusicThumbnail(renderer),
    });
  }
  return results;
}

async function ytmusicRequest(endpoint: string, payload: Record<string, unknown>): Promise<Record<string, unknown> | null> {
  if (!YTMUSIC_ENABLED) return null;
  const wait = POLITE_DELAY_MS - (Date.now() - lastRequestAt);
  if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
  lastRequestAt = Date.now();
  try {
    const response = await fetch(`${YTMUSIC_API}/${endpoint}?prettyPrint=false`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "User-Agent": YTMUSIC_UA,
        Accept: "application/json",
        "Accept-Language": "en-US,en;q=0.5",
        "X-YouTube-Client-Name": "67",
        "X-YouTube-Client-Version": YTMUSIC_CLIENT_VERSION,
        Origin: "https://music.youtube.com",
        Referer: "https://music.youtube.com/",
      },
      body: JSON.stringify({
        context: {
          client: {
            clientName: YTMUSIC_CLIENT_NAME,
            clientVersion: YTMUSIC_CLIENT_VERSION,
            hl: YTMUSIC_LANG,
            gl: YTMUSIC_REGION,
          },
        },
        ...payload,
      }),
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
    if (!response.ok) return null;
    return asRecord(await response.json());
  } catch {
    return null;
  }
}

export async function searchYtmusicSongs(query: string): Promise<YtmusicTrack[]> {
  const normalized = query.trim();
  if (!normalized || !YTMUSIC_ENABLED) return [];
  const payload = await ytmusicRequest("search", { query: normalized, params: YTMUSIC_SONGS_PARAMS });
  return payload ? parseYtmusicSongs(payload) : [];
}

export function buildYtmusicEntry(track: YtmusicTrack): SupplementaryEntry {
  const recordingId = ytmusicRecordingId(track.videoId);
  const albumTitle = track.album || track.title;
  const albumType =
    albumTitle && normalizeText(albumTitle) !== normalizeText(track.title) ? "Album" : "Single";
  return {
    recordingId,
    title: track.title,
    artistId: ytmusicArtistId(track.videoId),
    artistName: track.artist,
    albumId: ytmusicAlbumId(track.videoId),
    albumTitle,
    albumType,
    cover: track.cover,
    durationMs: track.durationMs,
    releaseDate: null,
    genre: null,
    label: null,
    syntheticArtist: true,
    hasSyntheticAlbum: true,
    sources: ["ytmusic"],
    isrc: null,
    deezerTrackId: null,
    deezerAlbumId: null,
    deezerArtistId: null,
    itunesTrackId: null,
    itunesCollectionId: null,
    itunesArtistId: null,
    musicbrainzRecording: false,
    ytmusicVideoId: track.videoId,
  };
}

export async function resolveYtmusic(artist: string, title: string, album: string | null = null): Promise<YtmusicTrack | null> {
  if (!YTMUSIC_ENABLED) return null;
  const queries = [`${artist} ${title}`.trim(), `${title} ${artist}`.trim(), album ? `${artist} ${title} ${album}`.trim() : ""]
    .filter((query, index, all) => query && all.indexOf(query) === index);
  for (const query of queries) {
    const candidates = await searchYtmusicSongs(query);
    let best: { score: number; candidate: YtmusicTrack } | null = null;
    for (const candidate of candidates.slice(0, 25)) {
      const { score, ok } = scoreCandidate(candidate.title, candidate.artist, title, artist, album, candidate.album || null);
      if (!ok) continue;
      if (!best || score > best.score) best = { score, candidate };
    }
    if (best) return best.candidate;
  }
  return null;
}

export async function enrichYtmusicAndStore(
  db: DatabaseSync,
  artist: string,
  title: string,
  album: string | null = null,
): Promise<SupplementaryEntry | null> {
  const track = await resolveYtmusic(artist, title, album);
  if (!track) return null;
  const entry = buildYtmusicEntry(track);
  storeSupplementaryEntry(db, entry);
  return entry;
}

export function buildEntry(input: {
  artist: string;
  title: string;
  album: string | null;
  deezer: DeezerTrack | null;
  itunes: ITunesTrack | null;
  mbRecording: MbRecording | null;
  mbArtist: { id: string; name: string } | null;
}): SupplementaryEntry | null {
  const { artist, title, album, deezer, itunes, mbRecording, mbArtist } = input;
  if (!deezer && !itunes && !mbRecording) return null;
  const displayTitle = deezer?.title || itunes?.title || mbRecording?.title || title;
  let displayArtist = artist;
  if (deezer && normalizeText(deezer.artist) === normalizeText(artist)) displayArtist = deezer.artist;
  else if (itunes && normalizeText(itunes.artist) === normalizeText(artist)) displayArtist = itunes.artist;
  else if (mbArtist) displayArtist = mbArtist.name;

  let albumTitle = deezer?.album || itunes?.album || "";
  if (!albumTitle && mbRecording?.releaseGroup) albumTitle = mbRecording.releaseGroup.title;
  albumTitle = albumTitle || album || displayTitle;
  const cover = deezer?.cover || itunes?.cover || null;
  const durationMs = itunes?.durationMs || deezer?.durationMs || mbRecording?.durationMs || null;
  const releaseDate = deezer?.releaseDate || itunes?.releaseDate || null;
  const genre = deezer?.genre || itunes?.genre || null;
  const label = deezer?.label || null;

  const mbArtistId = mbArtist?.id || mbRecording?.artistId || null;
  let recordingId: string;
  if (mbRecording?.id) recordingId = mbRecording.id;
  else if (deezer) recordingId = deezerRecordingId(deezer.trackId);
  else recordingId = itunesRecordingId(itunes!.trackId);

  let albumId: string;
  if (deezer?.albumId) albumId = deezerAlbumId(deezer.albumId);
  else if (itunes?.collectionId) albumId = itunesAlbumId(itunes.collectionId);
  else if (mbRecording?.releaseGroup?.id) albumId = mbRecording.releaseGroup.id;
  else albumId = recordingId;

  let artistId: string;
  let syntheticArtist = false;
  if (mbArtistId) artistId = mbArtistId;
  else if (deezer?.artistId) {
    artistId = deezerArtistId(deezer.artistId);
    syntheticArtist = true;
  } else if (itunes?.artistId) {
    artistId = itunesArtistId(itunes.artistId);
    syntheticArtist = true;
  } else {
    artistId = recordingId;
    syntheticArtist = true;
  }

  const recordType = (deezer?.recordType || "album").toLowerCase();
  let albumType = recordType === "single" ? "Single" : recordType === "ep" ? "EP" : "Album";
  if (!deezer && itunes) albumType = (itunes.trackNumber || 1) === 1 ? "Single" : "Album";
  const sources = [
    mbRecording ? "musicbrainz" : null,
    deezer ? "deezer" : null,
    itunes ? "itunes" : null,
  ].filter((source): source is string => Boolean(source));

  return {
    recordingId,
    title: displayTitle,
    artistId,
    artistName: displayArtist,
    albumId,
    albumTitle,
    albumType,
    cover,
    durationMs,
    releaseDate,
    genre,
    label,
    syntheticArtist,
    hasSyntheticAlbum: Boolean(deezer || itunes || !mbRecording?.releaseGroup),
    sources,
    isrc: deezer?.isrc || null,
    deezerTrackId: deezer?.trackId || null,
    deezerAlbumId: deezer?.albumId || null,
    deezerArtistId: deezer?.artistId || null,
    itunesTrackId: itunes?.trackId || null,
    itunesCollectionId: itunes?.collectionId || null,
    itunesArtistId: itunes?.artistId || null,
    musicbrainzRecording: Boolean(mbRecording),
  };
}

export async function enrichAndStore(db: DatabaseSync, artist: string, title: string, album: string | null = null): Promise<SupplementaryEntry | null> {
  const deezer = await resolveDeezer(artist, title, album);
  const itunes = await resolveItunes(artist, title, album);
  const mbRecording = await resolveMbRecording(artist, title);
  const mbArtist = await resolveMbArtist(artist);
  const entry = buildEntry({ artist, title, album, deezer, itunes, mbRecording, mbArtist });
  if (!entry) return null;
  try {
    if (deezer?.albumId) {
      const resolved = await resolveDeezerAlbum(deezer.albumId);
      storeSupplementaryAlbum(db, resolved, entry);
      return entry;
    }
    if (itunes?.collectionId) {
      const resolved = await resolveItunesAlbum(itunes.collectionId);
      storeSupplementaryAlbum(db, resolved, entry);
      return entry;
    }
  } catch {
    // Fall back to the single track entry if the album request fails.
  }
  storeSupplementaryEntry(db, entry);
  return entry;
}

async function enrichAlbumFromQuery(db: DatabaseSync, query: string, artist: string): Promise<void> {
  const searchQuery = `${query} ${artist}`.trim();
  for (const candidate of (await searchDeezerAlbums(searchQuery)).slice(0, MAX_CANDIDATES)) {
    try {
      const album = await resolveDeezerAlbum(candidate.sourceId);
      storeSupplementaryAlbum(db, album, null);
    } catch {
      // Try the next candidate or iTunes.
    }
    if (hasSupplementaryMatches(db, "albums", query, artist)) return;
  }
  for (const candidate of (await searchItunesAlbums(searchQuery)).slice(0, MAX_CANDIDATES)) {
    try {
      const album = await resolveItunesAlbum(candidate.sourceId);
      storeSupplementaryAlbum(db, album, null);
    } catch {
      // Try the next candidate.
    }
    if (hasSupplementaryMatches(db, "albums", query, artist)) return;
  }
}

const inFlight = new Map<string, Promise<void>>();

function tokensInHaystack(haystack: string, tokens: string[]): boolean {
  if (tokens.length === 0) return false;
  const normalized = normalizeText(haystack);
  const words = normalized.split(" ").filter(Boolean);
  return tokens.every((token) => words.some((word) => word.startsWith(token)) || (token.length > 2 && normalized.replace(/ /g, "").includes(token)));
}

async function enrichFromQuery(db: DatabaseSync, query: string, artist: string): Promise<void> {
  const tokens = queryTokens(`${query} ${artist}`.trim());
  const deezerArtists: Array<{ artist: string; title: string; album: string | null }> = [];
  try {
    const payload = asRecord(await requestJson(`${DEEZER_API}/search?${new URLSearchParams({ q: `${query} ${artist}`.trim(), limit: "10" })}`));
    const data = Array.isArray(payload.data) ? (payload.data as Record<string, unknown>[]) : [];
    for (const item of data) {
      const title = asString(item.title);
      const artistName = asString(asRecord(item.artist).name);
      if (!title || !artistName) continue;
      if (!tokensInHaystack(`${title} ${artistName}`, tokens)) continue;
      deezerArtists.push({ artist: artistName, title, album: asString(asRecord(item.album).title) || null });
      if (deezerArtists.length >= MAX_CANDIDATES) break;
    }
  } catch {
    // Deezer unavailable; iTunes/MusicBrainz remain.
  }
  for (const candidate of deezerArtists) {
    try {
      await enrichAndStore(db, candidate.artist, candidate.title, candidate.album);
    } catch {
      // Keep trying other sources.
    }
  }
  if (hasSupplementaryMatches(db, "tracks", query, artist)) return;

  const itunesCandidates: Array<{ artist: string; title: string; album: string | null }> = [];
  try {
    const payload = asRecord(
      await requestJson(`${ITUNES_API}?${new URLSearchParams({ term: `${query} ${artist}`.trim(), entity: "song", limit: "10" })}`),
    );
    const results = Array.isArray(payload.results) ? (payload.results as Record<string, unknown>[]) : [];
    for (const item of results) {
      const title = asString(item.trackName);
      const artistName = asString(item.artistName);
      if (!title || !artistName) continue;
      if (!tokensInHaystack(`${title} ${artistName}`, tokens)) continue;
      itunesCandidates.push({ artist: artistName, title, album: asString(item.collectionName) || null });
      if (itunesCandidates.length >= MAX_CANDIDATES) break;
    }
  } catch {
    // iTunes unavailable; MusicBrainz remains.
  }
  for (const candidate of itunesCandidates) {
    try {
      await enrichAndStore(db, candidate.artist, candidate.title, candidate.album);
    } catch {
      // Keep trying.
    }
  }
  if (hasSupplementaryMatches(db, "tracks", query, artist)) return;

  try {
    const payload = await musicbrainzGet("recording", { query: `${query} ${artist}`.trim(), limit: "5" });
    if (payload) {
      const recordings = Array.isArray(payload.recordings) ? (payload.recordings as Record<string, unknown>[]) : [];
      for (const recording of recordings) {
        const title = asString(recording.title);
        const credits = Array.isArray(recording["artist-credit"]) ? (recording["artist-credit"] as Record<string, unknown>[]) : [];
        const artistName = asString(credits[0]?.name);
        if (!title || !artistName) continue;
        if (!tokensInHaystack(`${title} ${artistName}`, tokens)) continue;
        await enrichAndStore(db, artistName, title, null);
        break;
      }
    }
  } catch {
    // MusicBrainz unavailable; YouTube Music remains.
  }
  if (hasSupplementaryMatches(db, "tracks", query, artist)) return;

  if (YTMUSIC_ENABLED) {
    try {
      const ytmusicQuery = `${query} ${artist}`.trim();
      const candidates = await searchYtmusicSongs(ytmusicQuery);
      for (const candidate of candidates.slice(0, 25)) {
        if (!tokensInHaystack(`${candidate.title} ${candidate.artist}`, tokens)) continue;
        storeSupplementaryEntry(db, buildYtmusicEntry(candidate));
        if (hasSupplementaryMatches(db, "tracks", query, artist)) return;
      }
    } catch {
      // YouTube Music unavailable; leave the query unmatched.
    }
  }
}

export async function fallbackEnrichQuery(db: DatabaseSync, query: string, kind: SupplementaryKind, artist = ""): Promise<void> {
  const cacheKey = `${kind}:${normalizeText(query)}:${normalizeText(artist)}`;
  const cached = cacheGet(db, cacheKey);
  if (cached !== null) return;
  const existing = inFlight.get(cacheKey);
  if (existing) return existing;
  const task = (async () => {
    try {
      if (kind === "albums") await enrichAlbumFromQuery(db, query, artist);
      else await enrichFromQuery(db, query, artist);
    } finally {
      const resolved = hasSupplementaryMatches(db, kind, query, artist);
      try {
        cacheSet(db, cacheKey, resolved, resolved ? 24 * 60 * 60 : 6 * 60 * 60);
      } catch {
        // Cache write failures must not fail the search response.
      }
      inFlight.delete(cacheKey);
    }
  })();
  inFlight.set(cacheKey, task);
  return task;
}
