import assert from "node:assert/strict";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, it } from "node:test";
import { createHybridHandler } from "./hybrid.ts";
import {
  buildSupplementaryDocs,
  deezerAlbumId,
  deezerRecordingId,
  getSupplementaryDoc,
  itunesAlbumId,
  itunesRecordingId,
  lookupSupplementaryIds,
  mergeSupplementaryArtistDoc,
  openSupplementaryDb,
  searchSupplementaryAlbums,
  searchSupplementaryTracks,
  storeSupplementaryEntry,
  type SupplementaryEntry,
} from "./supplementary.ts";

const cleanup: (() => void)[] = [];

afterEach(() => {
  while (cleanup.length > 0) cleanup.pop()?.();
});

function sampleEntry(overrides: Partial<SupplementaryEntry> = {}): SupplementaryEntry {
  return {
    recordingId: deezerRecordingId(1196456962),
    title: "SOS",
    artistId: "6dd245d1-b0f1-4d2e-a8d0-69942111ccd2",
    artistName: "Margot Todd",
    albumId: deezerAlbumId(197427952),
    albumTitle: "SOS",
    albumType: "Single",
    cover: "https://cdn-images.dzcdn.net/images/cover/x/1000x1000.jpg",
    durationMs: 241860,
    releaseDate: "2021-01-15",
    genre: "Pop",
    label: "Honeybee Music",
    syntheticArtist: false,
    hasSyntheticAlbum: true,
    sources: ["deezer", "itunes"],
    isrc: "USXB22100001",
    deezerTrackId: 1196456962,
    deezerAlbumId: 197427952,
    deezerArtistId: 52631942,
    itunesTrackId: 1547367045,
    itunesCollectionId: 1547367042,
    itunesArtistId: 42,
    musicbrainzRecording: false,
    ...overrides,
  };
}

describe("supplementary id convention", () => {
  it("derives Aurral-compatible synthetic ids", () => {
    assert.equal(deezerRecordingId(2469941485), "eeeeeeee-eeee-eeee-eeee-ee2469941485");
    assert.equal(deezerAlbumId(492310005), "bbbbbbbb-bbbb-bbbb-bbbb-bbb492310005");
    assert.equal(itunesRecordingId(1707227412), "ffffffff-ffff-ffff-ffff-ff1707227412");
    assert.equal(itunesAlbumId(1707227292), "fbfbfbfb-fbfb-fbfb-fbfb-fb1707227292");
    assert.throws(() => deezerAlbumId(1234567890));
  });
});

describe("supplementary sqlite store", () => {
  it("stores rows, docs, ids and answers token queries", () => {
    const dir = mkdtempSync(join(tmpdir(), "aurral-supp-test-"));
    cleanup.push(() => rmSync(dir, { recursive: true, force: true }));
    const db = openSupplementaryDb(join(dir, "supplementary.sqlite"));
    cleanup.push(() => db.close());
    const entry = sampleEntry();
    storeSupplementaryEntry(db, entry);
    const tracks = searchSupplementaryTracks(db, "margot todd sos", 24);
    assert.equal(tracks.length, 1);
    assert.equal(tracks[0]?.recordingId, entry.recordingId);
    assert.equal(tracks[0]?.albumTitle, "SOS");
    assert.equal(searchSupplementaryAlbums(db, "margot todd sos", 24).length, 1);
    assert.equal(getSupplementaryDoc(db, "album", entry.albumId)?.includes("Honeybee Music"), true);
    const ids = lookupSupplementaryIds(db, ["isrc:USXB22100001", "deezer-album:197427952", "deezer-artist:52631942"]);
    assert.equal(Object.keys(ids).length, 3);
    assert.equal((ids as Record<string, { recordingId: string | null }>)["isrc:USXB22100001"]?.recordingId, entry.recordingId);
    const { albumDoc } = buildSupplementaryDocs(entry);
    assert.equal((albumDoc.releases as Array<{ tracks: Array<{ recordingId: string }> }>)[0]?.tracks[0]?.recordingId, entry.recordingId);
  });

  it("merges supplementary albums and tracks into a real artist document", () => {
    const dir = mkdtempSync(join(tmpdir(), "aurral-supp-test-"));
    cleanup.push(() => rmSync(dir, { recursive: true, force: true }));
    const db = openSupplementaryDb(join(dir, "supplementary.sqlite"));
    cleanup.push(() => db.close());
    const entry = sampleEntry();
    storeSupplementaryEntry(db, entry);
    const merged = mergeSupplementaryArtistDoc(db, entry.artistId, {
      id: entry.artistId,
      name: "Margot Todd",
      albums: [{ id: "existing", title: "Release" }],
      topTracks: [],
    });
    assert.equal((merged.albums as unknown[]).length, 2);
    assert.equal((merged.albums as Array<{ id: string }>)[0]?.id, entry.albumId);
    assert.equal((merged.topTracks as Array<{ recordingId: string }>)[0]?.recordingId, entry.recordingId);
  });
});

describe("hybrid origin", () => {
  it("merges local search results, ids and local docs with upstream responses", async () => {
    const dir = mkdtempSync(join(tmpdir(), "aurral-hybrid-test-"));
    cleanup.push(() => rmSync(dir, { recursive: true, force: true }));
    const suppPath = join(dir, "supplementary.sqlite");
    const db = openSupplementaryDb(suppPath);
    const entry = sampleEntry();
    storeSupplementaryEntry(db, entry);
    db.close();

    const upstream = createServer((req, res) => {
      const url = new URL(req.url ?? "/", "http://localhost");
      const json = (body: unknown) => {
        res.writeHead(200, { "Content-Type": "application/json", "Cache-Control": "public, max-age=60" });
        res.end(JSON.stringify(body));
      };
      if (url.pathname === "/v1/search/track") {
        return json({
          tracks: [
            {
              recordingId: "11111111-1111-1111-1111-111111111111",
              title: "SOS",
              artistId: "22222222-2222-2222-2222-222222222222",
              artistName: "Rihanna",
              albumId: null,
              albumTitle: "SOS",
              cover: null,
              durationMs: 240000,
              listeners: 1000,
            },
          ],
        });
      }
      if (url.pathname === "/v1/ids") {
        return json({ ids: { "isrc:GBUM72207069": { recordingId: "f2a88fff-8264-4515-8e3f-0385b18720c4", albumId: null, artistId: null } } });
      }
      if (url.pathname === `/v1/artist/${entry.artistId}`) {
        return json({ id: entry.artistId, name: "Margot Todd", albums: [], topTracks: [], appearsOn: [], similar: [] });
      }
      if (url.pathname === `/v1/album/${entry.albumId}`) {
        return json({ id: entry.albumId, title: "upstream should not be used" });
      }
      if (url.pathname === "/_meta/status.json") {
        return json({ status: "ok", counts: { tracks: 1 } });
      }
      res.writeHead(404, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ error: "Not found" }));
    });
    await new Promise<void>((resolve) => upstream.listen(0, "127.0.0.1", resolve));
    cleanup.push(() => upstream.close());
    const upstreamPort = (upstream.address() as AddressInfo).port;

    const hybrid = createServer(
      createHybridHandler({
        upstreamBaseUrl: `http://127.0.0.1:${upstreamPort}`,
        supplementaryPath: suppPath,
        fallbackEnabled: false,
        rateLimitPerMin: 0,
      }),
    );
    await new Promise<void>((resolve) => hybrid.listen(0, "127.0.0.1", resolve));
    cleanup.push(() => hybrid.close());
    const base = `http://127.0.0.1:${(hybrid.address() as AddressInfo).port}`;

    const search = await fetch(`${base}/v1/search/track?q=margot%20todd%20sos&artist=Margot%20Todd`);
    const searchBody = (await search.json()) as { tracks: Array<{ recordingId: string }> };
    assert.equal(searchBody.tracks[0]?.recordingId, entry.recordingId);
    assert.equal(searchBody.tracks.some((track) => track.recordingId === "11111111-1111-1111-1111-111111111111"), true);

    const unified = await fetch(`${base}/v1/search?q=margot%20todd%20sos`);
    const unifiedBody = (await unified.json()) as { tracks: Array<{ recordingId: string; artistName: string }> };
    assert.equal(unifiedBody.tracks[0]?.recordingId, entry.recordingId);

    const ids = await fetch(`${base}/v1/ids?keys=isrc:USXB22100001,isrc:GBUM72207069`);
    const idsBody = (await ids.json()) as { ids: Record<string, unknown> };
    assert.ok(idsBody.ids["isrc:USXB22100001"]);
    assert.ok(idsBody.ids["isrc:GBUM72207069"]);

    const album = await fetch(`${base}/v1/album/${entry.albumId}`);
    const albumBody = (await album.json()) as { title: string; releases: Array<{ tracks: Array<{ recordingId: string }> }> };
    assert.equal(albumBody.title, "SOS");
    assert.equal(albumBody.releases[0]?.tracks[0]?.recordingId, entry.recordingId);

    const artist = await fetch(`${base}/v1/artist/${entry.artistId}`);
    const artistBody = (await artist.json()) as { albums: Array<{ id: string }>; topTracks: Array<{ recordingId: string }> };
    assert.equal(artistBody.albums[0]?.id, entry.albumId);
    assert.equal(artistBody.topTracks[0]?.recordingId, entry.recordingId);

    const status = await fetch(`${base}/_meta/status.json`);
    assert.equal(((await status.json()) as { status: string }).status, "ok");

    const health = await fetch(`${base}/_health`);
    assert.equal(((await health.json()) as { mode: string }).mode, "hybrid");
  });
});
