# AurralBrainz fork changes

This is an unofficial GPL-3.0 fork of [lklynet/aurralbrainz](https://github.com/lklynet/aurralbrainz)
maintained for a self-hosted Aurral instance. It keeps the upstream HTTP API and SQLite
database layout unchanged so an existing Aurral install only needs a new `METADATA_BASE_URL`
(or Settings → Metadata → Base URL); no client change is required.

## Changes

### 1. Configurable track listener floor

`aurral_data/search_index.py` reads `TRACK_MIN_LISTENERS`, and the fork defaults it to `0`
(upstream default was `25`). `search_sync.py` imports the same constant, so daily incremental
syncs stay aligned.

- `TRACK_MIN_LISTENERS=0` indexes every MusicBrainz recording with a ListenBrainz stat row.
  This fixes track search for low-listen recordings (for example Zoe Wees — "All I Want
  (For Christmas)", recording `f2a88fff-8264-4515-8e3f-0385b18720c4`, 16 listeners).
- Query-cost implication: the floor is applied at **index build** time, not at query time, so
  search latency is governed by FTS5 and row ordering rather than the WHERE clause. Lowering
  the floor increases `tracks.sqlite` row count and size substantially (MusicBrainz has tens of
  millions of recordings; the upstream build reports ~44M recordings before the floor),
  lengthens the DuckDB scan and FTS build, and increases daily delta volume and origin storage.
  Set `TRACK_MIN_LISTENERS=25` (or any positive integer) on memory-constrained builders to keep
  the upstream trade-off. Raise it, never query it at request time.

### 2. Keyless supplementary catalogue sources

New stdlib-only module `aurral_data/supplementary.py` enriches the catalogue from the keyless
[public Deezer API](https://developers.deezer.com/api) and the
[iTunes Search API](https://performance-partners.apple.com/search-api), using MusicBrainz WS/2
as the authority when the recording exists there. The hybrid origin also has a fourth keyless
query-time source, YouTube Music, described below.

The module includes a `cleanup` subcommand for removing wrong or junk catalogue entries safely:
it snapshots the database to `<db>.pre-cleanup.bak` by default (or `--backup-path`, which must not
already exist), deletes in one `BEGIN IMMEDIATE` transaction, and reports the removed counts as
JSON. Selectors are repeatable `--artist-id`, `--album-id`, `--track-id`, `--artist-name`,
`--album-title`, and `--cache-key` (exact `enrichment_cache` keys); `--dry-run` prints the targets
without writing or creating a backup. For example:

```sh
python3 aurral_data/supplementary.py --db /srv/aurralbrainz/supplementary.sqlite \
  cleanup --album-id bbbbbbbb-bbbb-bbbb-bbbb-bbb000000001 --backup-path supplement.pre-cleanup.bak
```

- **Album-level tracklists**: enriching a track fetches its parent album's complete tracklist
  (`/album/{id}` + paginated `/album/{id}/tracks` on Deezer, or `/lookup?id=<collectionId>&entity=song`
  on iTunes) and stores every track under the synthetic conventions below, not just the matched
  track. The synthetic album document's release contains the full ordered tracklist (positions,
  disc numbers, per-track artists/credits, ISRC-backed `/v1/ids` rows).
- **Album search entries**: album-name searches are filled from Deezer `/search/album?q=`
  (filtered and scored locally, because Deezer's ranking can bury exact matches) and from
  iTunes `/search?entity=album` followed by `lookup?entity=song` when Deezer has no match. A
  stored album row and its full document are surfaced by `/v1/search/album` and `/v1/search`.
- **Pre-seeded / batch path** (`supplementary.py enrich`, `seed`, `apply`, `enrich-album`,
  `search-album`, `backfill`, `cleanup`, `list-albums`): resolves tracks/albums against Deezer
  (primary), iTunes (cross-check and fallback), and MusicBrainz WS/2 recording/artist search. It writes a
  small `supplementary.sqlite` whose `tracks`, `albums`, and `artists` tables mirror
  `search_index.py`, plus synthetic `album_docs` / `artist_docs`, `album_sources` (completeness
  state) and `/v1/ids` keys. `backfill` re-enriches albums already stored by older single-track
  entries; it sleeps `BACKFILL_DELAY` (default 0.5 s) between albums and `API_MIN_INTERVAL`
  (default 0.15 s) between requests, for gentle keyless-API use.
  - With a full upstream build, set `SUPPLEMENTARY_DB=/path/to/supplementary.sqlite` when
    `search_index.py` runs (or call `supplementary.py apply --origin-dir <out>`): rows are merged
    into `artists.sqlite`/`albums.sqlite`/`tracks.sqlite`, docs into `docs.sqlite`, and ISRC/Deezer
    keys into the `ids` table.
- **Hybrid origin mode** (`UPSTREAM_BASE_URL=https://data.aurral.org`): `origin/server.ts`
  serves the upstream origin through the fork's own `origin/hybrid.ts` and merges local
  supplementary matches, IDs, album docs, and artist album/track lists into the responses. This
  is the deployment for hosts that cannot run the MusicBrainz mirror + DuckDB build.
  - `FALLBACK_ENABLED=1` (default) runs `origin/fallback.ts` when a track, album, or unified
    search has no local supplementary match: it queries Deezer, then iTunes, then MusicBrainz
    WS/2, then **YouTube Music** (InnerTube anonymous `WEB_REMIX` search, no key or account),
    stores any matcher into `supplementary.sqlite`, and repeats the search. YouTube Music is last
    so Deezer/iTunes/MusicBrainz metadata and MBIDs win when present; it fills track/unified
    misses (title, artist, album, duration, thumbnail, `music.youtube.com/watch?v=<videoId>`
    link) for songs that only YouTube Music lists, and does not replace the Deezer/iTunes
    album-tracklist search path. YouTube Music search uses the `songs` filter and requires every
    query token to appear in the candidate title/artist so wrong songs are not stored. Set
    `YTMUSIC_FALLBACK_ENABLED=0` to disable just the YouTube Music source, or
    `YTMUSIC_CLIENT_VERSION`/`YTMUSIC_LANG`/`YTMUSIC_REGION` to override the anonymous WEB_REMIX
    client context. Positive and negative results are cached in `enrichment_cache` (24 h / 6 h)
    so repeat searches do not hit the network. Artist-search misses (`/v1/search/artist`) and
    labels never trigger inline enrichment. Set `FALLBACK_ENABLED=0` to disable query-time
    enrichment entirely as an instant rollback to a strictly pre-seeded catalogue.
    Anonymous InnerTube endpoints are unofficial and can throttle or change shape; failures are
    swallowed so the upstream search path is unaffected, and the source is last in the chain.
  - Empty fallback responses that timed out at `FALLBACK_SYNC_WAIT_MS` are sent with
    `Cache-Control: no-store` so clients do not pin a 12–24 h empty search result while the
    background enrichment is still landing.
  - Synchronous fallback is capped by `FALLBACK_SYNC_WAIT_MS` (default 2500 ms): fast matches
    merge into the response; slower enrichment keeps running in the background and lands in
    `supplementary.sqlite` for subsequent requests, keeping responses under Aurral's 8 s metadata
    timeout (library scans send many unmatched artist/album queries).
  - `SUPPLEMENTARY_DB` defaults to `<DATA_DIR>/supplementary.sqlite`.
  - `UPSTREAM_USER_AGENT` defaults to `Aurral/3.4.0` when the client User-Agent is not
    `Aurral/...` (data.aurral.org's edge requires that prefix).
  - `RATE_LIMIT_PER_MIN` defaults to 600 (upstream origin default is 60 per client IP).

### Synthetic ID convention

Non-MusicBrainz entries use deterministic UUID-shaped IDs that follow Aurral's existing
Deezer-derived convention (`eeeeeeee-eeee-eeee-eeee-ee2469941485` for recording/track ID
`2469941485`), so null-MBID-capable Aurral code paths accept them unchanged:

| Kind | Pattern | Example |
|---|---|---|
| Deezer recording | `eeeeeeee-eeee-eeee-eeee-ee` + 10-digit Deezer track ID | `eeeeeeee-eeee-eeee-eeee-ee1196456962` |
| Deezer release group / album (IDs < 1e9) | `bbbbbbbb-bbbb-bbbb-bbbb-bbb` + 9-digit Deezer album ID | `bbbbbbbb-bbbb-bbbb-bbbb-bbb197427952` |
| Deezer release group / album (IDs >= 1e9) | `bbbbbbbb-bbbb-bbbb-bbbb-bb` + 10-digit Deezer album ID | `bbbbbbbb-bbbb-bbbb-bbbb-bb1234567890` |
| Deezer release | `dddddddd-dddd-dddd-dddd-ddd` + 9-digit (or `dd` + 10-digit) album ID | `dddddddd-dddd-dddd-dddd-ddd197427952` |
| Deezer release track | `cccccccc-cccc-cccc-cccc-cc` + 10-digit Deezer track ID | `cccccccc-cccc-cccc-cccc-cc1196456962` |
| Deezer artist | `aaaaaaaa-aaaa-aaaa-aaaa-aaa` + 9-digit (or `aa` + 10-digit) artist ID | `aaaaaaaa-aaaa-aaaa-aaaa-aaa052631942` |
| iTunes recording | `ffffffff-ffff-ffff-ffff-ff` + 10-digit iTunes track ID | `ffffffff-ffff-ffff-ffff-ff1547367045` |
| iTunes collection / album | `fbfbfbfb-fbfb-fbfb-fbfb-fb` + 10-digit iTunes collection ID | `fbfbfbfb-fbfb-fbfb-fbfb-fb1547367042` |
| iTunes artist | `fafafafa-fafa-fafa-fafa-fa` + 10-digit iTunes artist ID | `fafafafa-fafa-fafa-fafa-fa0000000042` |
| YouTube Music recording | `99999999-9999-` + zero-padded 17-hex (of the 11-char videoId's 66-bit base64url value) split 4-4-12 | `99999999-9999-0000-ab95-fa16650e0fd4` (`KuV_hZlDg-U`) |
| YouTube Music album (single entry) | same encoding with `99999999-9998-` prefix | `99999999-9998-0000-ab95-fa16650e0fd4` |
| YouTube Music artist (synthetic) | same encoding with `99999999-9997-` prefix | `99999999-9997-0000-ab95-fa16650e0fd4` |

Rules:

- MusicBrainz wins when a matching recording exists: the real recording MBID is used (the
  listener-floor case keeps the MBID; only the album grouping may be the Deezer/iTunes single so
  the album page has metadata). Real artist MBIDs are used when MusicBrainz resolves the artist.
- Deezer wins over iTunes when both match, because Deezer exposes ISRC, UPC, label and album
  dates. iTunes fills gaps or provides the entry when Deezer misses.
- All IDs are lowercase UUID strings; the last UUID group is always 12 hex characters. Deezer
  album/artist IDs are 9 digits historically but can be 10 digits now, so the last group uses a
  three-letter prefix for 9-digit IDs and a two-letter prefix for 10-digit IDs (the decoder tells
  them apart by whether the third character is a letter). The IDs are stored in the supplementary
  search tables and returned by `/v1/search*`, `/v1/ids`, and the synthetic album/artist documents.
- Multi-track album documents carry every track in release order (including per-track artist
  credits when the track artist differs from the album artist) and each album track gets an
  `isrc:<code>` → recording/album/artist mapping in `/v1/ids` when Deezer supplies it.
- Synthetic albums have a matching `/v1/album/<id>` document with release status `Official`,
  the full tracklist, label/covers from the source, and links back to the source.
- `/v1/ids` maps `isrc:<code>`, `deezer-album:<id>`, `deezer-artist:<id>`, and
  `ytmusic-video:<videoId>` to these IDs.
- YouTube Music uses valid hex prefixes (`9999`/`9998`/`9997` as the second UUID group) so the
  synthetic IDs still match the origin's lowercase-hex UUID validation; the 11-character
  base64url video ID is encoded as a 66-bit integer into 17 lowercase hex digits, padded to the
  20 trailing hex positions across UUID groups 3–5. The deterministic ID is the video lookup
  identity; `/v1/ids` also carries `ytmusic-video:<videoId>` for direct lookups.

## Deployment (hybrid origin on a small host)

The full upstream pipeline needs a MusicBrainz database-only mirror, ListenBrainz dumps, and a
DuckDB build store with 5–7 GB RAM per step, so the Pi-class host runs only the origin in hybrid
mode (Node 24 + a small SQLite file):

```sh
# seed or update supplementary entries (stdlib Python, keyless)
python3 aurral_data/supplementary.py --db /srv/aurralbrainz/supplementary.sqlite \
  enrich --artist "Margot Todd" --title "SOS" --album "SOS"

# run the origin
UPSTREAM_BASE_URL=https://data.aurral.org \
SUPPLEMENTARY_DB=/srv/aurralbrainz/supplementary.sqlite \
DATA_DIR=/srv/aurralbrainz PORT=8081 node origin/server.ts
```

Then point Aurral at `http://<origin-host>:<port>` via Settings → Metadata → Base URL or
`METADATA_BASE_URL`. Rollback is the previous URL (`https://data.aurral.org`).

## Upstream sync and images

- `.github/workflows/sync-upstream.yml` runs daily: it fetches `lklynet/aurralbrainz@main`,
  trial-merges it into `sync/upstream`, opens/updates a PR against `main` when clean, and opens
  an issue when it conflicts. Nothing is force-merged; a human merges with a merge commit.
  Requires the `SYNC_PAT` repository secret (contents, workflows, issues, pull-requests).
- `.github/workflows/build-image.yml` builds `linux/amd64` and `linux/arm64` images on
  `v*-aurral.*` tags and publishes `ghcr.io/<owner>/aurralbrainz:<upstream>-aurral.<n>` plus the
  moving `:latest` tag. Default branch changes never auto-deploy.

## Licence

GPL-3.0-only, same as upstream. The `LICENSE` file is unchanged. Publishing a modified image or
source is distribution under GPL-3: the corresponding source is this public repository, and the
image is labelled with its source repository.
