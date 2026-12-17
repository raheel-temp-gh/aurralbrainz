import type { IncomingMessage, ServerResponse } from "node:http";
import type { DatabaseSync } from "node:sqlite";
import { fallbackEnrichQuery } from "./fallback.ts";
import {
  checksum,
  getSupplementaryDoc,
  lookupSupplementaryIds,
  mergeSupplementaryArtistDoc,
  openSupplementaryDb,
  searchSupplementaryAlbums,
  searchSupplementaryArtists,
  searchSupplementaryTracks,
} from "./supplementary.ts";

const MAX_AGE = 12 * 60 * 60;
const SEARCH_SWR = 24 * 60 * 60;
const DEFAULT_LIMIT = 24;
const MAX_LIMIT = 50;
const DOC_CACHE_CONTROL = "public, max-age=86400, stale-while-revalidate=86400";
const SEARCH_CACHE_CONTROL = `public, max-age=${MAX_AGE}, stale-while-revalidate=${SEARCH_SWR}`;
const NOT_FOUND_CACHE_CONTROL = "public, max-age=300";
const UPSTREAM_TIMEOUT_MS = Number.parseInt(process.env.UPSTREAM_TIMEOUT_MS || "15000", 10);
const DEFAULT_UPSTREAM_UA = process.env.UPSTREAM_USER_AGENT || "Aurral/3.4.0";
const ENV_FALLBACK_SYNC_WAIT_MS = Number.parseInt(process.env.FALLBACK_SYNC_WAIT_MS || "2500", 10);
const DEFAULT_FALLBACK_SYNC_WAIT_MS = Number.isFinite(ENV_FALLBACK_SYNC_WAIT_MS) && ENV_FALLBACK_SYNC_WAIT_MS >= 0 ? ENV_FALLBACK_SYNC_WAIT_MS : 2500;
const ID_KEY = /^(?:isrc:[A-Z0-9]{12}|deezer-(?:album|artist):\d{1,20}|ytmusic-video:[A-Za-z0-9_-]{11})$/;

export type HybridOptions = {
  upstreamBaseUrl: string;
  supplementaryPath: string;
  fallbackEnabled?: boolean;
  fallbackSyncWaitMs?: number;
  rateLimitPerMin?: number;
};

type UpstreamResponse = {
  status: number;
  headers: Headers;
  body: Buffer;
};

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    (timer as { unref?: () => void }).unref?.();
  });
}

function parseLimit(raw: string | null, fallback = DEFAULT_LIMIT): number {
  const parsed = Number.parseInt(raw ?? "", 10);
  if (!Number.isFinite(parsed) || parsed <= 0) return fallback;
  return Math.min(parsed, MAX_LIMIT);
}

function sendJson(
  req: IncomingMessage,
  res: ServerResponse,
  status: number,
  body: unknown,
  cacheControl: string,
  extraHeaders: Record<string, string> = {},
) {
  const payload = Buffer.from(JSON.stringify(body));
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": String(payload.byteLength),
    "Cache-Control": cacheControl,
    "Access-Control-Allow-Origin": "*",
    ...extraHeaders,
  });
  res.end(req.method === "HEAD" ? undefined : payload);
}

function sendDoc(req: IncomingMessage, res: ServerResponse, doc: unknown, status = 200) {
  const payload = Buffer.from(JSON.stringify(doc));
  const etag = checksum(payload.toString("utf-8"));
  const ifNoneMatch = req.headers["if-none-match"];
  if (status === 200 && typeof ifNoneMatch === "string" && ifNoneMatch.split(",").map((part) => part.trim().replace(/^W\//, "")).includes(`"${etag}"`)) {
    res.writeHead(304, {
      ETag: `"${etag}"`,
      "Cache-Control": DOC_CACHE_CONTROL,
      "Access-Control-Allow-Origin": "*",
    });
    res.end();
    return;
  }
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": String(payload.byteLength),
    "Cache-Control": status === 200 ? DOC_CACHE_CONTROL : NOT_FOUND_CACHE_CONTROL,
    "Access-Control-Allow-Origin": "*",
    ETag: `"${etag}"`,
  });
  res.end(req.method === "HEAD" ? undefined : payload);
}

function sendUpstream(req: IncomingMessage, res: ServerResponse, upstream: UpstreamResponse) {
  const headers: Record<string, string> = {
    "Content-Type": upstream.headers.get("content-type") || "application/json; charset=utf-8",
    "Content-Length": String(upstream.body.byteLength),
    "Cache-Control": upstream.headers.get("cache-control") || "no-store",
    "Access-Control-Allow-Origin": "*",
  };
  const etag = upstream.headers.get("etag");
  if (etag) headers.ETag = etag;
  res.writeHead(upstream.status, headers);
  res.end(req.method === "HEAD" ? undefined : upstream.body);
}

function mergeList<T extends Record<string, unknown>>(local: T[], upstream: unknown, idKey: string, limit: number): T[] {
  const upstreamItems = Array.isArray(upstream) ? (upstream.filter((item) => item && typeof item === "object") as T[]) : [];
  if (local.length === 0) return upstreamItems;
  const seen = new Set<string>();
  const merged: T[] = [];
  for (const item of local) {
    const id = String(item[idKey] ?? "");
    if (id && seen.has(id)) continue;
    if (id) seen.add(id);
    merged.push(item);
  }
  for (const item of upstreamItems) {
    const id = String(item[idKey] ?? "");
    if (id && seen.has(id)) continue;
    if (id) seen.add(id);
    merged.push(item);
  }
  return merged.slice(0, limit);
}

export function createHybridHandler(options: HybridOptions) {
  const db = openSupplementaryDb(options.supplementaryPath);
  const upstreamBase = options.upstreamBaseUrl.replace(/\/+$/, "");
  const fallbackEnabled = options.fallbackEnabled !== false;
  const fallbackSyncWaitMs = Math.max(0, options.fallbackSyncWaitMs ?? DEFAULT_FALLBACK_SYNC_WAIT_MS);
  const limitPerMin = options.rateLimitPerMin ?? 600;
  const buckets = new Map<string, { count: number; resetAt: number }>();

  function allow(key: string): boolean {
    if (limitPerMin <= 0) return true;
    const now = Date.now();
    const current = buckets.get(key);
    if (!current || current.resetAt <= now) {
      buckets.set(key, { count: 1, resetAt: now + 60_000 });
      return true;
    }
    if (current.count >= limitPerMin) return false;
    current.count += 1;
    return true;
  }

  async function upstreamRequest(req: IncomingMessage, pathAndQuery: string): Promise<UpstreamResponse> {
    const incomingUa = req.headers["user-agent"];
    const userAgent =
      typeof incomingUa === "string" && /^Aurral\//i.test(incomingUa.trim()) ? incomingUa.trim() : DEFAULT_UPSTREAM_UA;
    const response = await fetch(`${upstreamBase}${pathAndQuery}`, {
      method: req.method === "HEAD" ? "HEAD" : "GET",
      headers: { Accept: "application/json", "User-Agent": userAgent },
      signal: AbortSignal.timeout(UPSTREAM_TIMEOUT_MS),
    });
    const body = req.method === "HEAD" ? Buffer.alloc(0) : Buffer.from(await response.arrayBuffer());
    return { status: response.status, headers: response.headers, body };
  }

  function parseUpstreamJson(upstream: UpstreamResponse): unknown {
    if (upstream.status !== 200) return null;
    try {
      return JSON.parse(upstream.body.toString("utf-8"));
    } catch {
      return null;
    }
  }

  async function handleSearch(req: IncomingMessage, res: ServerResponse, path: string, url: URL) {
    const rawQuery = (url.searchParams.get("q") ?? url.searchParams.get("query") ?? "").trim();
    const artist = (url.searchParams.get("artist") ?? "").trim();
    const limit = parseLimit(url.searchParams.get("limit"));
    const legacy = path.startsWith("/search/");

    if (!rawQuery) {
      if (legacy) return sendJson(req, res, 200, [], "no-store");
      if (path === "/v1/search") return sendJson(req, res, 200, { artists: [], albums: [], tracks: [], labels: [] }, "no-store");
      if (path === "/v1/search/artist") return sendJson(req, res, 200, { artists: [] }, "no-store");
      if (path === "/v1/search/album") return sendJson(req, res, 200, { albums: [] }, "no-store");
      if (path === "/v1/search/track") return sendJson(req, res, 200, { tracks: [] }, "no-store");
      if (path === "/v1/search/label") return sendJson(req, res, 200, { labels: [] }, "no-store");
    }

    if (legacy) {
      try {
        const upstream = await upstreamRequest(req, `${url.pathname}${url.search}`);
        return sendUpstream(req, res, upstream);
      } catch {
        return sendJson(req, res, 503, { error: "Upstream metadata server unavailable" }, "no-store");
      }
    }

    const kind =
      path === "/v1/search/artist" ? "artists" : path === "/v1/search/album" ? "albums" : path === "/v1/search/track" ? "tracks" : path === "/v1/search" ? "unified" : "labels";

    const localMatches = () => ({
      artists: kind === "artists" || kind === "unified" ? searchSupplementaryArtists(db, rawQuery, limit) : [],
      albums: kind === "albums" || kind === "unified" ? searchSupplementaryAlbums(db, rawQuery, limit, artist) : [],
      tracks: kind === "tracks" || kind === "unified" ? searchSupplementaryTracks(db, rawQuery, limit, artist) : [],
    });

    let local = localMatches();
    let fallbackTimedOut = false;
    const fallbackKind = kind === "tracks" || kind === "albums" || kind === "unified";
    if (fallbackEnabled && fallbackKind && local.artists.length + local.albums.length + local.tracks.length === 0) {
      const enrichment = (async () => {
        if (kind === "albums") {
          await fallbackEnrichQuery(db, rawQuery, "albums", artist);
        } else if (kind === "unified") {
          await fallbackEnrichQuery(db, rawQuery, "tracks", artist);
          if (localMatches().albums.length === 0) await fallbackEnrichQuery(db, rawQuery, "albums", artist);
        } else {
          await fallbackEnrichQuery(db, rawQuery, "tracks", artist);
        }
      })().catch(() => {
        // A fallback failure must never fail the upstream search path.
      });
      fallbackTimedOut = await Promise.race([enrichment.then(() => false), delay(fallbackSyncWaitMs).then(() => true)]);
      local = localMatches();
    }
    const searchCacheControl =
      fallbackTimedOut && local.artists.length + local.albums.length + local.tracks.length === 0
        ? "no-store"
        : SEARCH_CACHE_CONTROL;

    let upstream: UpstreamResponse;
    try {
      upstream = await upstreamRequest(req, `${url.pathname}${url.search}`);
    } catch {
      if (local.artists.length + local.albums.length + local.tracks.length > 0) {
        if (kind === "unified") {
          return sendJson(
            req,
            res,
            200,
            { artists: local.artists, albums: local.albums, tracks: local.tracks, labels: [] },
            searchCacheControl,
          );
        }
        if (kind === "artists") return sendJson(req, res, 200, { artists: local.artists }, searchCacheControl);
        if (kind === "albums") return sendJson(req, res, 200, { albums: local.albums }, searchCacheControl);
        return sendJson(req, res, 200, { tracks: local.tracks }, searchCacheControl);
      }
      return sendJson(req, res, 503, { error: "Upstream metadata server unavailable" }, "no-store");
    }

    const payload = parseUpstreamJson(upstream);
    if (payload === null) {
      if (local.artists.length + local.albums.length + local.tracks.length > 0) {
        if (kind === "unified") {
          return sendJson(
            req,
            res,
            200,
            { artists: local.artists, albums: local.albums, tracks: local.tracks, labels: [] },
            searchCacheControl,
          );
        }
        if (kind === "artists") return sendJson(req, res, 200, { artists: local.artists }, searchCacheControl);
        if (kind === "albums") return sendJson(req, res, 200, { albums: local.albums }, searchCacheControl);
        return sendJson(req, res, 200, { tracks: local.tracks }, searchCacheControl);
      }
      return sendUpstream(req, res, upstream);
    }

    const body = payload && typeof payload === "object" ? (payload as Record<string, unknown>) : {};
    if (kind === "unified") {
      return sendJson(
        req,
        res,
        200,
        {
          artists: mergeList(local.artists, body.artists, "id", limit),
          albums: mergeList(local.albums, body.albums, "id", limit),
          tracks: mergeList(local.tracks, body.tracks, "recordingId", limit),
          labels: Array.isArray(body.labels) ? body.labels : [],
        },
        searchCacheControl,
      );
    }
    if (kind === "artists") {
      return sendJson(req, res, 200, { artists: mergeList(local.artists, body.artists, "id", limit) }, searchCacheControl);
    }
    if (kind === "albums") {
      return sendJson(req, res, 200, { albums: mergeList(local.albums, body.albums, "id", limit) }, searchCacheControl);
    }
    if (kind === "tracks") {
      return sendJson(req, res, 200, { tracks: mergeList(local.tracks, body.tracks, "recordingId", limit) }, searchCacheControl);
    }
    return sendUpstream(req, res, upstream);
  }

  async function handleIds(req: IncomingMessage, res: ServerResponse, url: URL) {
    const keys = [...new Set((url.searchParams.get("keys") ?? "").split(","))]
      .filter((key) => ID_KEY.test(key))
      .sort()
      .slice(0, 100);
    if (keys.length === 0) return sendJson(req, res, 200, { ids: {} }, "no-store");
    const local = lookupSupplementaryIds(db, keys);
    let upstreamIds: Record<string, unknown> = {};
    try {
      const upstream = await upstreamRequest(req, `${url.pathname}${url.search}`);
      const parsed = parseUpstreamJson(upstream);
      if (parsed && typeof parsed === "object" && "ids" in parsed) {
        const ids = (parsed as Record<string, unknown>).ids;
        if (ids && typeof ids === "object") upstreamIds = ids as Record<string, unknown>;
      }
    } catch {
      // Local IDs still answer when the upstream is unavailable.
    }
    return sendJson(req, res, 200, { ids: { ...upstreamIds, ...local } }, SEARCH_CACHE_CONTROL);
  }

  function hasArtistExtras(artistId: string): boolean {
    const row = db.prepare("SELECT 1 AS ok FROM albums WHERE artist_id = ? UNION SELECT 1 FROM tracks WHERE artist_id = ? LIMIT 1").get(artistId, artistId);
    return Boolean(row);
  }

  async function handleDoc(req: IncomingMessage, res: ServerResponse, kind: "album" | "artist", id: string, pathAndQuery: string) {
    const localDocText = getSupplementaryDoc(db, kind, id);
    if (localDocText) {
      try {
        return sendDoc(req, res, JSON.parse(localDocText));
      } catch {
        // Fall through to upstream on malformed local doc.
      }
    }
    if (kind === "album" || !hasArtistExtras(id)) {
      try {
        const upstream = await upstreamRequest(req, pathAndQuery);
        return sendUpstream(req, res, upstream);
      } catch {
        return sendJson(req, res, 503, { error: "Upstream metadata server unavailable" }, "no-store");
      }
    }
    let upstream: UpstreamResponse | null = null;
    try {
      upstream = await upstreamRequest(req, pathAndQuery);
    } catch {
      upstream = null;
    }
    const payload = upstream ? parseUpstreamJson(upstream) : null;
    if (payload && typeof payload === "object") {
      try {
        return sendDoc(req, res, mergeSupplementaryArtistDoc(db, id, payload as Record<string, unknown>));
      } catch {
        return sendDoc(req, res, payload);
      }
    }
    if (upstream) return sendUpstream(req, res, upstream);
    return sendJson(req, res, 503, { error: "Upstream metadata server unavailable" }, "no-store");
  }

  return (req: IncomingMessage, res: ServerResponse) => {
    const method = req.method ?? "GET";
    if (method === "OPTIONS") {
      res.writeHead(204, {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
        "Access-Control-Max-Age": "86400",
      });
      res.end();
      return;
    }
    if (method !== "GET" && method !== "HEAD") {
      res.writeHead(405, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("Method not allowed");
      return;
    }

    let url: URL;
    try {
      url = new URL(req.url ?? "/", "http://localhost");
    } catch {
      res.writeHead(400, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("Bad request");
      return;
    }
    const path = url.pathname.replace(/\/+$/, "") || "/";
    const pathAndQuery = `${url.pathname}${url.search}`;
    const client = req.socket.remoteAddress ?? "unknown";

    if (path === "/_health") {
      try {
        db.prepare("SELECT 1").get();
        return sendJson(req, res, 200, { ok: true, mode: "hybrid", upstream: upstreamBase }, "no-store");
      } catch (error) {
        return sendJson(req, res, 503, { ok: false, error: error instanceof Error ? error.message : String(error) }, "no-store");
      }
    }

    if (path.startsWith("/v1/search") || path === "/search/artist" || path === "/search/album") {
      if (!allow(`search:${client}`)) return sendJson(req, res, 429, { error: "Too many requests" }, "no-store", { "Retry-After": "60" });
      void handleSearch(req, res, path, url).catch((error) => {
        if (!res.headersSent) sendJson(req, res, 500, { error: error instanceof Error ? error.message : String(error) }, "no-store");
      });
      return;
    }

    if (path === "/v1/ids") {
      if (!allow(`ids:${client}`)) return sendJson(req, res, 429, { error: "Too many requests" }, "no-store", { "Retry-After": "60" });
      void handleIds(req, res, url).catch((error) => {
        if (!res.headersSent) sendJson(req, res, 500, { error: error instanceof Error ? error.message : String(error) }, "no-store");
      });
      return;
    }

    if (path.startsWith("/v1/album/")) {
      const id = decodeURIComponent(path.slice("/v1/album/".length)).trim().toLowerCase();
      void handleDoc(req, res, "album", id, pathAndQuery).catch((error) => {
        if (!res.headersSent) sendJson(req, res, 500, { error: error instanceof Error ? error.message : String(error) }, "no-store");
      });
      return;
    }

    if (path.startsWith("/v1/artist/")) {
      const id = decodeURIComponent(path.slice("/v1/artist/".length)).trim().toLowerCase();
      void handleDoc(req, res, "artist", id, pathAndQuery).catch((error) => {
        if (!res.headersSent) sendJson(req, res, 500, { error: error instanceof Error ? error.message : String(error) }, "no-store");
      });
      return;
    }

    void upstreamRequest(req, pathAndQuery)
      .then((upstream) => sendUpstream(req, res, upstream))
      .catch(() => {
        if (!res.headersSent) sendJson(req, res, 503, { error: "Upstream metadata server unavailable" }, "no-store");
      });
  };
}
