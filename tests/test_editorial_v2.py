import csv
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock
from uuid import UUID

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "aurral_data"))

import duckdb

from editorial_generators import (
    city_scene_editions,
    craft_editions,
    credit_editions,
    label_editions,
    mood_editions,
    movement_editions,
    prepare_editorial_views,
    pulse_editions,
    reference_editions,
    women_editions,
)
from editorial_meta import EditorialMetaPaths, load_editorial_meta
from editorial_recipes import (
    CHANNEL_BY_KEY,
    CITY_SCENES,
    CRAFT_RECIPES,
    MOOD_RECIPES,
    MOVEMENTS,
    WOMEN_CHANNELS,
)
from editorial_tracks import build_editorial_tracks
from editorial_v2 import EditorialCatalog, build_and_publish_editorial_v2
from playlist_pools import Genre
from songs import VARIOUS_ARTISTS
from worlds import louvain_communities, world_editions


def uid(n: int) -> str:
    return str(UUID(int=n))


class MemoryPublisher:
    def __init__(self, db_path: Path, dry_run: bool = False):
        self.state = sqlite3.connect(db_path)
        self.dry_run = dry_run
        self.docs: dict[str, dict] = {}

    def add(self, path: str, document: dict) -> None:
        self.docs[path] = json.loads(json.dumps(document))

    def close(self) -> None:
        self.state.close()


def create_base_tables(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""
        CREATE OR REPLACE TABLE core (
            id UUID, name VARCHAR, image VARCHAR, genres VARCHAR[], doc VARCHAR
        );
        CREATE OR REPLACE TABLE summaries (
            rg UUID, title VARCHAR, type VARCHAR, secondaryTypes VARCHAR[],
            releaseStatuses VARCHAR[], firstReleaseDate VARCHAR,
            rating STRUCT(count BIGINT, value DOUBLE), cover VARCHAR, trackCount BIGINT,
            artistId UUID, artistIds UUID[], bootlegOnly BOOLEAN
        );
        CREATE OR REPLACE TABLE recordings (
            recording UUID, title VARCHAR, rg UUID, durationMs BIGINT, artist UUID, official BOOLEAN
        );
        CREATE OR REPLACE TABLE labels (
            id UUID, name VARCHAR, type VARCHAR, country VARCHAR, disambiguation VARCHAR,
            aliases VARCHAR[], oldIds VARCHAR[], links VARCHAR
        );
        CREATE OR REPLACE TABLE label_releases (
            label UUID, rg UUID, catalogNumber VARCHAR
        );
        CREATE OR REPLACE TABLE recording_stats (recording UUID, listeners BIGINT);
        CREATE OR REPLACE TABLE artist_stats (artist UUID, listeners BIGINT);
    """)


def write_csv(path: Path, rows: list[list[object]]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerows(rows)
    return path


class EditorialV2Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.con = duckdb.connect(":memory:")
        self.con.execute("""
            CREATE OR REPLACE TEMP MACRO significant(x, digits) AS CASE WHEN x < 10 ** digits THEN x
                ELSE (x // (10 ** (floor(log10(x)) - (digits - 1)))::BIGINT) * (10 ** (floor(log10(x)) - (digits - 1)))::BIGINT END
        """)
        self.con.execute("""
            CREATE OR REPLACE TEMP MACRO shown(x) AS CASE
                WHEN coalesce(x, 0) < 10 THEN 0
                WHEN coalesce(x, 0) < 50 THEN 10
                WHEN coalesce(x, 0) < 100 THEN 50
                ELSE significant(coalesce(x, 0), 1)
            END
        """)
        self.addCleanup(self.con.close)
        create_base_tables(self.con)

    def _insert_track(
        self,
        *,
        idx: int,
        artist_name: str,
        title: str,
        genres: list[str],
        year: int = 2015,
        listeners: int = 5000,
        secondary: list[str] | None = None,
        rg_artist_id: str | None = None,
        duration_ms: int = 210_000,
        release_date: str | None = None,
        album_title: str | None = None,
        cover: str | None = None,
        artist_id_override: str | None = None,
        album_id_override: str | None = None,
        recording_id_override: str | None = None,
    ) -> tuple[str, str, str]:
        aid = artist_id_override or uid(10_000 + idx)
        rg = album_id_override or uid(20_000 + idx)
        rid = recording_id_override or uid(30_000 + idx)
        rdate = release_date or f"{year}-06-15"
        self.con.execute(
            "INSERT INTO core (id, name, image, genres) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING"
            if False
            else "DELETE FROM core WHERE id = ?",
            [aid],
        )
        self.con.execute(
            "INSERT INTO core (id, name, image, genres) VALUES (?, ?, ?, ?)",
            [aid, artist_name, f"https://img/artist/{idx}.jpg", genres],
        )
        self.con.execute("DELETE FROM artist_stats WHERE artist = ?", [aid])
        self.con.execute("INSERT INTO artist_stats VALUES (?, ?)", [aid, listeners * 2])
        self.con.execute("DELETE FROM summaries WHERE rg = ?", [rg])
        self.con.execute(
            """
            INSERT INTO summaries (rg, title, type, secondaryTypes, releaseStatuses, firstReleaseDate, cover, artistId, artistIds, bootlegOnly)
            VALUES (?, ?, 'Album', ?, ['Official'], ?, ?, ?, ?, false)
            """,
            [
                rg,
                album_title or f"Album {idx}",
                secondary or [],
                rdate,
                cover or f"https://img/album/{idx}.jpg",
                rg_artist_id or aid,
                [rg_artist_id or aid],
            ],
        )
        self.con.execute(
            "INSERT INTO recordings VALUES (?, ?, ?, ?, ?, true)",
            [rid, title, rg, duration_ms, aid],
        )
        self.con.execute("INSERT INTO recording_stats VALUES (?, ?)", [rid, listeners])
        return aid, rg, rid

    def test_recipes_are_valid_and_follow_editorial_constraints(self):
        seen_ids: set[str] = set()
        for group in (MOOD_RECIPES, MOVEMENTS, CITY_SCENES, CRAFT_RECIPES):
            for recipe in group:
                self.assertNotIn(recipe.id, seen_ids, f"duplicate id {recipe.id}")
                seen_ids.add(recipe.id)
                self.assertLessEqual(len(recipe.description), 85, f"long description on {recipe.id}")
                self.assertNotIn("—", recipe.name + recipe.description)
                for ch in recipe.channels:
                    self.assertIn(ch, CHANNEL_BY_KEY, f"unknown channel {ch} on {recipe.id}")
        for recipe in WOMEN_CHANNELS:
            self.assertNotIn(recipe.id, seen_ids)
            seen_ids.add(recipe.id)
            self.assertIn(recipe.channel, CHANNEL_BY_KEY)
            self.assertLessEqual(len(recipe.description), 85)
            self.assertNotIn("—", recipe.name + recipe.description)

    def test_editorial_tracks_hygiene_filters_troll_tags_va_and_anchors_original_year(self):
        aid = uid(1)
        self._insert_track(
            idx=1,
            artist_name="Toto",
            title="Africa",
            genres=["Classic Rock", "Pagan Black Metal"],
            year=1982,
            listeners=10000,
            artist_id_override=aid,
            album_id_override=uid(101),
            recording_id_override=uid(201),
        )
        self.con.execute(
            """
            INSERT INTO summaries (rg, title, type, secondaryTypes, releaseStatuses, firstReleaseDate, cover, artistId, artistIds, bootlegOnly)
            VALUES (?, 'Best of 2005 Hits', 'Album', [], ['Official'], '2005-01-01', 'https://img/va.jpg', ?, [?], false)
            """,
            [uid(102), VARIOUS_ARTISTS, VARIOUS_ARTISTS],
        )
        self.con.execute(
            "INSERT INTO recordings VALUES (?, 'Africa', ?, 295000, ?, true)",
            [uid(202), uid(102), aid],
        )
        self.con.execute("INSERT INTO recording_stats VALUES (?, ?)", [uid(202), 50000])
        self.con.execute(
            "INSERT INTO recordings VALUES (?, 'Africa (Karaoke Version)', ?, 295000, ?, true)",
            [uid(203), uid(101), aid],
        )
        self.con.execute("INSERT INTO recording_stats VALUES (?, ?)", [uid(203), 9000])

        genre_counts = write_csv(
            self.dir / "genre_counts.csv",
            [[aid, "Classic Rock", 40], [aid, "Soft Rock", 12], [aid, "Pagan Black Metal", 1]],
        )
        load_editorial_meta(self.con, EditorialMetaPaths(genre_counts=genre_counts))
        build_editorial_tracks(self.con, date(2026, 4, 15), set())

        rows = self.con.execute(
            "SELECT title, year, genres, is_va, is_studio FROM editorial_tracks"
        ).fetchall()
        self.assertEqual(len(rows), 1)
        title, year, genres, is_va, is_studio = rows[0]
        self.assertEqual(title, "Africa")
        self.assertEqual(year, 1982)
        self.assertFalse(is_va)
        self.assertTrue(is_studio)
        self.assertIn("Classic Rock", genres)
        self.assertIn("Soft Rock", genres)
        self.assertNotIn("Pagan Black Metal", genres)

    def test_mood_editions_expands_anchors_over_related_graph(self):
        anchor_aid, _, anchor_rid = self._insert_track(
            idx=1,
            artist_name="Phoebe Bridgers",
            title="Scott Street",
            genres=["Indie Folk"],
            listeners=10000,
        )
        related: dict[str, dict[str, float]] = {anchor_rid: {}}
        graph_rids: set[str] = set()
        for i in range(2, 42):
            _, _, rid = self._insert_track(
                idx=i,
                artist_name=f"Folk Artist {i}",
                title=f"Quiet Song {i}",
                genres=["Indie Folk"],
                listeners=500 + i * 10,
            )
            related[anchor_rid][rid] = 0.85
            related[rid] = {anchor_rid: 0.85}
            graph_rids.add(rid)

        load_editorial_meta(self.con, EditorialMetaPaths())
        build_editorial_tracks(self.con, date(2026, 4, 15), set())
        prepare_editorial_views(self.con)

        editions = {e.id: e for e in mood_editions(self.con, date(2026, 4, 15), related)}
        self.assertIn("mood-cozy-coffeeshop", editions)
        cozy = editions["mood-cozy-coffeeshop"]
        self.assertEqual(cozy.name, "Cozy Coffeeshop")
        self.assertGreaterEqual(len(cozy.tracks), 30)
        self.assertIn(anchor_rid, {t["recordingId"] for t in cozy.tracks})
        self.assertGreaterEqual(len({t["recordingId"] for t in cozy.tracks} & graph_rids), 25)

    def test_label_editions_rejects_conglomerates_and_incoherent_rosters(self):
        l_good = uid(9001)
        l_major = uid(9002)
        l_heritage = uid(9003)
        l_mixed = uid(9004)
        for lid, name, country in [
            (l_good, "Warp Records", "GB"),
            (l_major, "Universal Music Group", "US"),
            (l_heritage, "Blue Note Records", "US"),
            (l_mixed, "Random Grab Bag Label", "US"),
        ]:
            self.con.execute(
                "INSERT INTO labels (id, name, country) VALUES (?, ?, ?)", [lid, name, country]
            )

        for i in range(1, 36):
            _, rg, _ = self._insert_track(
                idx=i, artist_name=f"Warp Artist {i}", title=f"Beat {i}", genres=["Electronic", "IDM"], listeners=2000 + i
            )
            self.con.execute("INSERT INTO label_releases VALUES (?, ?, ?)", [l_good, rg, f"WARP{i}"])
            self.con.execute("INSERT INTO label_releases VALUES (?, ?, ?)", [l_major, rg, f"UMG{i}"])

        for i in range(100, 128):
            _, rg, _ = self._insert_track(
                idx=i, artist_name=f"Jazz Artist {i}", title=f"Standard {i}", genres=["Jazz", "Hard Bop"], listeners=3000 + i
            )
            self.con.execute("INSERT INTO label_releases VALUES (?, ?, ?)", [l_heritage, rg, f"BN{i}"])

        for i in range(200, 236):
            _, rg, _ = self._insert_track(
                idx=i, artist_name=f"Mixed Artist {i}", title=f"Song {i}", genres=[f"Genre-{i}"], listeners=4000 + i
            )
            self.con.execute("INSERT INTO label_releases VALUES (?, ?, ?)", [l_mixed, rg, f"MIX{i}"])

        load_editorial_meta(self.con, EditorialMetaPaths())
        build_editorial_tracks(self.con, date(2026, 4, 15), set())
        prepare_editorial_views(self.con)

        labels = {e.id: e for e in label_editions(self.con, date(2026, 4, 15))}
        self.assertIn("label-warp", labels)
        self.assertIn("label-blue-note", labels)
        self.assertNotIn("label-universal", labels)
        self.assertNotIn("label-random-grab-bag-label", labels)
        self.assertEqual(labels["label-warp"].name, "Sound of Warp")
        self.assertLessEqual(len(labels["label-warp"].description), 85)

    def test_cities_movements_women_credits_and_craft_generators(self):
        seattle_id = uid(5001)
        washington_id = uid(5002)
        london_id = uid(5003)
        producer_id = uid(6001)
        composer_id = uid(6002)
        self.con.execute(
            "INSERT INTO core (id, name, image, genres) VALUES (?, 'Rick Rubin', 'https://img/rubin.jpg', ['Rock'])",
            [producer_id],
        )
        self.con.execute(
            "INSERT INTO core (id, name, image, genres) VALUES (?, 'Joe Hisaishi', 'https://img/hisaishi.jpg', ['Film Score'])",
            [composer_id],
        )

        artist_meta_rows = []
        credits_rows = []
        link_rows = []

        for i in range(1, 32):
            aid, _, rid = self._insert_track(
                idx=i,
                artist_name=f"Seattle Band {i}",
                title=f"Grunge Track {i}",
                genres=["Grunge", "Alternative Rock"],
                year=1991 + (i % 4),
                listeners=4000 + i * 10,
                duration_ms=130_000,
            )
            artist_meta_rows.append([aid, "Female", "Person", 1988, seattle_id, "Seattle", "City", seattle_id, "Seattle", "City"])
            credits_rows.append(["producer", producer_id, "Rick Rubin", rid])
            credits_rows.append(["instrument", "", "banjo", rid])
            link_rows.append(["sampled", rid, 10 + i])
            link_rows.append(["cover", rid, 1])

        _, _, late_rid = self._insert_track(
            idx=99,
            artist_name="Modern Band",
            title="Too Late Grunge",
            genres=["Grunge"],
            year=2022,
            listeners=90000,
        )
        artist_meta_rows.append([uid(10_099), "Male", "Group", 2020, london_id, "London", "City", london_id, "London", "City"])

        for i in range(40, 82):
            aid, _, rid = self._insert_track(
                idx=i,
                artist_name="Joe Hisaishi" if i < 55 else f"Orchestra {i}",
                title=f"Theme {i}",
                genres=["Film Score", "Soundtrack"],
                year=2001,
                listeners=2500 + i,
                secondary=["Soundtrack"],
                artist_id_override=composer_id if i < 55 else None,
            )
            credits_rows.append(["composer", composer_id, "Joe Hisaishi", rid])

        meta_paths = EditorialMetaPaths(
            artist_meta=write_csv(self.dir / "artist_meta.csv", artist_meta_rows),
            area_containment=write_csv(
                self.dir / "areas.csv",
                [[seattle_id, washington_id, "Washington", "Subdivision", 1]],
            ),
            credits=write_csv(self.dir / "credits.csv", credits_rows),
            recording_links=write_csv(self.dir / "links.csv", link_rows),
        )
        load_editorial_meta(self.con, meta_paths)
        build_editorial_tracks(self.con, date(2026, 4, 15), set())
        prepare_editorial_views(self.con)

        cities = {e.id: e for e in city_scene_editions(self.con, date(2026, 4, 15))}
        self.assertIn("city-seattle", cities)
        self.assertEqual(cities["city-seattle"].region, "Seattle")

        movements = {e.id: e for e in movement_editions(self.con, date(2026, 4, 15))}
        self.assertIn("era-seattle-grunge", movements)
        grunge_ids = {t["recordingId"] for t in movements["era-seattle-grunge"].tracks}
        self.assertNotIn(late_rid, grunge_ids)
        self.assertTrue(all(1988 <= t["year"] <= 1996 for t in movements["era-seattle-grunge"].tracks))

        women = {e.id: e for e in women_editions(self.con, date(2026, 4, 15))}
        self.assertIn("women-rock", women)
        self.assertFalse(women["women-rock"].prefer_album_cover)

        credits_ed = {e.id: e for e in credit_editions(self.con, date(2026, 4, 15))}
        self.assertIn("producer-rick-rubin", credits_ed)
        self.assertEqual(credits_ed["producer-rick-rubin"].image, "https://img/rubin.jpg")
        self.assertIn("composer-joe-hisaishi", credits_ed)
        self.assertEqual(credits_ed["composer-joe-hisaishi"].name, "Scored by Joe Hisaishi")

        crafts = {e.id: e for e in craft_editions(self.con, date(2026, 4, 15))}
        self.assertIn("craft-banjo", crafts)
        self.assertIn("craft-most-sampled", crafts)
        self.assertIn("craft-covers-rock", crafts)
        self.assertIn("screen-film-classics", crafts)

    def test_worlds_louvain_separates_scenes_persists_catalog_ids_and_writes_evidence(self):
        cluster_a: list[str] = []
        cluster_b: list[str] = []
        for i in range(1, 51):
            _, _, rid = self._insert_track(
                idx=i, artist_name=f"Gaze Artist {i}", title=f"Haze {i}", genres=["Shoegaze", "Dream Pop"], year=1992, listeners=2000 + i
            )
            cluster_a.append(rid)
        for i in range(101, 151):
            _, _, rid = self._insert_track(
                idx=i, artist_name=f"Dub Artist {i}", title=f"Echo {i}", genres=["Dub Techno", "Ambient Techno"], year=2016, listeners=2000 + i
            )
            cluster_b.append(rid)

        related: dict[str, dict[str, float]] = {}
        for group in (cluster_a, cluster_b):
            for idx_u, u in enumerate(group):
                nbrs = {}
                for offset in range(1, 12):
                    v = group[(idx_u + offset) % len(group)]
                    nbrs[v] = 0.85
                related[u] = nbrs
        related[cluster_a[0]][cluster_b[0]] = 0.25
        related[cluster_b[0]][cluster_a[0]] = 0.25

        load_editorial_meta(self.con, EditorialMetaPaths())
        build_editorial_tracks(self.con, date(2026, 4, 15), set())
        prepare_editorial_views(self.con)

        catalog_file = self.dir / "worlds_catalog.json"
        catalog_file.write_text(json.dumps({
            "version": 1,
            "worlds": [{
                "id": "world-velvet-fuzz",
                "name": "Velvet Fuzz",
                "description": "Reverb-soaked guitars and floating vocals.",
                "channels": ["indie-alternative"],
                "moods": ["dreamy"],
                "moments": ["late-night"],
                "coreIds": cluster_a[:30],
            }],
        }), encoding="utf-8")
        evidence_file = self.dir / "worlds_evidence.jsonl"

        worlds = world_editions(
            self.con,
            date(2026, 4, 15),
            related,
            catalog_path=catalog_file,
            evidence_path=evidence_file,
            resolutions=(1.0,),
            min_tracks=40,
            min_artists=35,
        )
        by_id = {w.id: w for w in worlds}
        self.assertEqual(len(worlds), 2)
        self.assertIn("world-velvet-fuzz", by_id)
        self.assertEqual(by_id["world-velvet-fuzz"].name, "Velvet Fuzz")

        unmatched = [w for w in worlds if w.id != "world-velvet-fuzz"][0]
        self.assertNotIn(" + ", unmatched.name)
        evidence_lines = [json.loads(line) for line in evidence_file.read_text().splitlines() if line.strip()]
        self.assertEqual(len(evidence_lines), 1)
        self.assertEqual(evidence_lines[0]["id"], unmatched.id)

    def test_shipped_worlds_catalog_entries_are_clean_and_unique(self):
        from worlds import CATALOG_PATH, load_worlds_catalog
        entries = load_worlds_catalog(CATALOG_PATH)
        self.assertGreaterEqual(len(entries), 100)
        seen_ids: set[str] = set()
        seen_names: set[str] = set()
        for entry in entries:
            wid = entry["id"]
            name = entry["name"]
            desc = entry.get("description") or ""
            self.assertNotIn(wid, seen_ids)
            self.assertNotIn(name.casefold(), seen_names)
            self.assertTrue(2 <= len(name) <= 32, f"bad name len: {name}")
            self.assertTrue(12 <= len(desc) <= 85, f"bad desc len: {desc}")
            self.assertNotIn("\u2014", name + desc)
            self.assertTrue(all(c in CHANNEL_BY_KEY for c in entry.get("channels") or ()))
            self.assertTrue(entry.get("channels"))
            seen_ids.add(wid)
            seen_names.add(name.casefold())

    def test_duration_refresh_keeps_the_current_edition_and_updates_its_version(self):
        import build
        from editorial_generators import EditorialItem

        aid, rg, rid = self._insert_track(idx=1, artist_name="Robert John", title="Sad Eyes",
                                          genres=["Aor"], duration_ms=191000)
        self.con.execute("CREATE TABLE album_docs (rg UUID, doc VARCHAR)")
        release = {"status": "Official", "media": [{"position": 1, "format": "CD"}],
                   "tracks": [{"recordingId": rid, "mediumNumber": 1, "durationMs": 255000}]}
        self.con.execute("INSERT INTO album_docs VALUES (?, ?)", [rg, json.dumps({"releases": [release]})])
        pub = MemoryPublisher(self.dir / "published.db")
        self.addCleanup(pub.close)
        catalog = EditorialCatalog(pub, date.today(), {})
        track = {"artistId": aid, "albumId": rg, "recordingId": rid, "durationMs": 191000}
        catalog.add(EditorialItem("rock", "Rock", "Classic rock", "movement", 1, ["rock"], [track]))
        catalog.finish()
        first = pub.docs["editorial"]["playlists"][0]
        for dry in (True, False, False):
            pub.dry_run = dry
            build.refresh_editorial_durations(self.con, pub, ["rock"])
            updated = pub.docs["editorial"]["playlists"][0]
            self.assertEqual(updated, {**first, "version": updated["version"]})
            self.assertEqual(updated["version"][0], "1")
            self.assertEqual(pub.docs["editorial/rock/1"]["tracks"], [{**track, "durationMs": 255000}])
            self.assertEqual(pub.docs["editorial-artists/00"]["artists"][aid]["rock"], updated["version"])
            self.assertEqual(self.con.execute("SELECT durationMs FROM recordings").fetchone()[0],
                             191000 if dry else 255000)

    def test_editorial_catalog_deduplicates_covers_rotates_slots_and_links_related(self):
        recent = self.dir / "recent"
        recent.mkdir()
        today = date(2026, 4, 15)
        for i in range(1, 36):
            aid, _, rid = self._insert_track(
                idx=i,
                artist_name=f"Indie Act {i}",
                title=f"Dream Track {i}",
                genres=["Indie Folk", "Dream Pop"],
                year=2025,
                listeners=10000 - i * 50,
                cover=f"https://img/cover/{i}.jpg",
            )
            if i == 1:
                self.con.execute("UPDATE core SET name = 'Phoebe Bridgers' WHERE id = ?", [aid])
                self.con.execute("UPDATE recordings SET title = 'Scott Street' WHERE recording = ?", [rid])

        pools = {
            "indie-folk": Genre(
                key="indie-folk",
                name="Indie Folk",
                artists=[
                    {
                        "id": uid(10_000 + i),
                        "name": f"Indie Act {i}",
                        "image": f"https://img/artist/{i}.jpg",
                        "listeners": 10000 - i * 50,
                        "genres": ["Indie Folk", "Dream Pop"],
                        "tracks": [
                            {
                                "recordingId": uid(30_000 + i),
                                "title": f"Dream Track {i}",
                                "albumId": uid(20_000 + i),
                                "albumTitle": f"Album {i}",
                                "cover": f"https://img/cover/{i}.jpg",
                                "durationMs": 210_000,
                                "year": 2025,
                                "listeners": 10000 - i * 50,
                            }
                        ],
                    }
                    for i in range(1, 36)
                ],
                related=[],
                popularity=50000,
                editions=[],
            )
        }

        pub = MemoryPublisher(self.dir / "published.db")
        self.addCleanup(pub.close)
        counts = build_and_publish_editorial_v2(
            self.con,
            pub,
            today,
            pools,
            recent,
            set(),
            EditorialMetaPaths(),
            None,
            self.dir,
            worlds_catalog_path=self.dir / "empty_worlds.json",
        )
        self.assertIn("editorial", pub.docs)
        directory = pub.docs["editorial"]
        self.assertEqual(directory["version"], 2)
        self.assertGreaterEqual(len(directory["playlists"]), 3)
        self.assertGreater(sum(counts.values()), 0)

        images = [p["image"] for p in directory["playlists"] if p.get("image")]
        self.assertEqual(len(images), len(set(images)))

        first = directory["playlists"][0]
        detail_key = f"editorial/{first['id']}/{first['version'][0]}"
        self.assertIn(detail_key, pub.docs)
        detail = pub.docs[detail_key]
        self.assertEqual(detail["version"], first["version"])
        self.assertTrue(len(detail["relatedIds"]) > 0)
        self.assertEqual(len(first["sigArtists"]), 6)

        artist_shard = pub.docs["editorial-artists/00"]["artists"]
        sample_artist = detail["tracks"][0]["artistId"]
        self.assertEqual(artist_shard[sample_artist][first["id"]], first["version"])

        pub.state.commit()
        pub.close()

        pub2 = MemoryPublisher(self.dir / "published.db")
        self.addCleanup(pub2.close)
        next_week = today + timedelta(days=7)
        build_and_publish_editorial_v2(
            self.con,
            pub2,
            next_week,
            pools,
            recent,
            set(),
            EditorialMetaPaths(),
            None,
            self.dir,
            worlds_catalog_path=self.dir / "empty_worlds.json",
        )
        updated = {p["id"]: p for p in pub2.docs["editorial"]["playlists"]}
        weekly_item = next(p for p in directory["playlists"] if p["archetype"] in ("mood", "moment"))
        self.assertNotEqual(updated[weekly_item["id"]]["version"][0], weekly_item["version"][0])

    def test_pulse_editions_builds_channel_fresh_now_rising_and_year(self):
        recent = self.dir / "recent-pulse"
        recent.mkdir()
        today = date(2026, 4, 17)
        now_rids = []
        for i in range(1, 36):
            self._insert_track(
                idx=i,
                artist_name=f"Fresh Rock {i}",
                title=f"New Single {i}",
                genres=["Rock", "Classic Rock"],
                year=2026,
                listeners=500 + i * 10,
                release_date=(today - timedelta(days=i % 20)).isoformat(),
            )
        for i in range(101, 136):
            _, _, rid = self._insert_track(
                idx=i,
                artist_name=f"Catalog Rock {i}",
                title=f"Classic Anthem {i}",
                genres=["Rock", "Classic Rock"],
                year=2020,
                listeners=500 + i * 10,
                release_date="2020-05-01",
            )
            now_rids.append(rid)

        day_con = duckdb.connect(":memory:")
        try:
            for offset in range(15):
                day = today - timedelta(days=offset)
                is_current = 0 < offset <= 7
                rows = []
                for idx_r, rid in enumerate(now_rids):
                    users = (14 + (idx_r % 5)) if is_current else 8
                    for u in range(users):
                        rows.append((day, rid, u + 1 + offset * 100))
                day_con.execute("CREATE OR REPLACE TEMP TABLE d (day DATE, recording UUID, user_id BIGINT)")
                day_con.executemany("INSERT INTO d VALUES (?, ?::UUID, ?)", rows)
                day_con.execute(f"COPY d TO '{recent / f'{day.isoformat()}.parquet'}' (FORMAT parquet)")
        finally:
            day_con.close()

        load_editorial_meta(self.con, EditorialMetaPaths())
        build_editorial_tracks(self.con, today, set())
        prepare_editorial_views(self.con)

        items = {e.id: e for e in pulse_editions(self.con, today, recent, set())}
        self.assertIn("pulse-fresh", items)
        self.assertIn("pulse-now", items)
        self.assertIn("pulse-fresh-rock", items)
        self.assertEqual(items["pulse-fresh-rock"].name, "Hot New Rock")
        self.assertIn("pulse-now-rock", items)
        self.assertEqual(items["pulse-now-rock"].name, "Rock Now")

    def test_louvain_communities_handles_empty_graph(self):
        self.assertEqual(louvain_communities([]), [])

    def test_cached_edition_refreshes_metadata_without_rotating_tracks(self):
        from editorial_generators import EditorialItem
        from editorial_v2 import EditorialCatalog

        pub = MemoryPublisher(self.dir / "published.db")
        self.addCleanup(pub.close)
        day = date(2026, 4, 15)
        tracks_v1 = [
            {
                "recordingId": uid(9001),
                "title": "Frozen Track",
                "artistId": uid(9002),
                "artistName": "Artist One",
                "albumId": uid(9003),
                "albumTitle": "Album One",
                "cover": "https://img/1.jpg",
                "durationMs": 200_000,
                "year": 2024,
            }
        ]
        tracks_v2 = [
            {
                "recordingId": uid(9011),
                "title": "Different Track",
                "artistId": uid(9012),
                "artistName": "Artist Two",
                "albumId": uid(9013),
                "albumTitle": "Album Two",
                "cover": "https://img/2.jpg",
                "durationMs": 210_000,
                "year": 2024,
            }
        ]

        cat1 = EditorialCatalog(pub, day, {})
        cat1.add(EditorialItem(
            id="world-test1234",
            name="2020s Indie Scene",
            description="Old fallback description.",
            archetype="scene",
            tier=1,
            channels=["indie-alternative"],
            tracks=tracks_v1,
            rotation_kind="weekly",
        ))
        cat1.finish()

        cat2 = EditorialCatalog(pub, day, {})
        cat2.add(EditorialItem(
            id="world-test1234",
            name="Windmill Weirdos",
            description="Wild genre turns and theatrical post-punk.",
            archetype="scene",
            tier=1,
            channels=["indie-alternative"],
            moods=["raw"],
            moments=["late-night"],
            energy=74,
            valence=48,
            tracks=tracks_v2,
            rotation_kind="weekly",
        ))
        cat2.finish()

        entry = cat2.entries["world-test1234"]
        self.assertEqual(entry["name"], "Windmill Weirdos")
        self.assertEqual(entry["description"], "Wild genre turns and theatrical post-punk.")
        self.assertEqual(entry["energy"], 74)
        self.assertEqual(entry["valence"], 48)
        self.assertEqual([t["recordingId"] for t in cat2.tracks_by_id["world-test1234"]], [uid(9001)])

    def test_mood_editions_filters_acoustic_and_audio_energy_outliers(self):
        today = date(2026, 4, 15)
        audio: dict[str, tuple[float, ...]] = {}
        for i in range(1, 70):
            _, _, rid = self._insert_track(
                idx=400 + i,
                artist_name=f"Metal Band {i}",
                title=f"Riff Storm {i}",
                genres=["Metal", "Heavy Metal"],
                year=2015,
                listeners=5000 - i * 10,
            )
            audio[rid] = (0.7, 0.05, 0.9, 0.1, 0.3, 0.7, 0.05, 0.1, 0.1, 0.5)

        _, _, acoustic_ballad = self._insert_track(
            idx=501,
            artist_name="Famous Metal Band",
            title="Sleep (acoustic version)",
            genres=["Metal", "Heavy Metal"],
            year=2015,
            listeners=500_000,
        )
        audio[acoustic_ballad] = (0.1, 0.95, 0.02, 0.05, 0.2, 0.05, 0.92, 0.6, 0.2, 0.3)

        _, _, quiet_interlude = self._insert_track(
            idx=502,
            artist_name="Quiet Metal Interlude",
            title="Still Water",
            genres=["Metal", "Heavy Metal"],
            year=2015,
            listeners=400_000,
        )
        audio[quiet_interlude] = (0.15, 0.85, 0.05, 0.05, 0.2, 0.05, 0.9, 0.7, 0.8, 0.2)

        build_editorial_tracks(self.con, today, set())
        prepare_editorial_views(self.con)
        items = {item.id: item for item in mood_editions(self.con, today, audio=audio)}
        self.assertIn("mood-metal-workout", items)
        picked = {t["recordingId"] for t in items["mood-metal-workout"].tracks}
        self.assertNotIn(acoustic_ballad, picked)
        self.assertNotIn(quiet_interlude, picked)

    def test_female_rage_excludes_male_and_untagged_rock_artists(self):
        today = date(2026, 4, 15)
        artist_meta_rows = []
        tag_rows = []

        for i in range(1, 20):
            aid, _, _ = self._insert_track(
                idx=600 + i,
                artist_name=f"Solo Woman {i}",
                title=f"Scream {i}",
                genres=["Alternative Rock", "Grunge"],
                year=1998,
                listeners=5000 - i * 10,
            )
            artist_meta_rows.append([aid, "Female", "Person", 1995, "", "", "", "", "", ""])

        for i in range(1, 12):
            aid, _, _ = self._insert_track(
                idx=630 + i,
                artist_name=f"Frontwoman Band {i}",
                title=f"Riot {i}",
                genres=["Punk Rock", "Alternative Rock"],
                year=2002,
                listeners=4800 - i * 10,
            )
            artist_meta_rows.append([aid, "Female", "Group", 2000, "", "", "", "", "", ""])

        tagged_band, _, tagged_rid = self._insert_track(
            idx=660,
            artist_name="Tagged Frontwoman Band",
            title="Glass Shatter",
            genres=["Punk Rock", "Alternative Rock"],
            year=1999,
            listeners=12_000,
        )
        tag_rows.append(["artist", tagged_band, "female vocals", 5])

        riot_band, _, riot_rid = self._insert_track(
            idx=661,
            artist_name="Riot Band",
            title="Burn It Down",
            genres=["Riot Grrrl", "Punk Rock"],
            year=1994,
            listeners=11_000,
        )

        male_band, _, male_band_rid = self._insert_track(
            idx=662,
            artist_name="Foo Fighters",
            title="Everlong",
            genres=["Alternative Rock", "Grunge", "Punk Rock"],
            year=1997,
            listeners=900_000,
        )
        artist_meta_rows.append([male_band, "Male", "Group", 1994, "", "", "", "", "", ""])
        tag_rows.append(["artist", male_band, "female vocals", 1])

        male_solo, _, male_solo_rid = self._insert_track(
            idx=663,
            artist_name="Iggy Pop",
            title="Lust for Life",
            genres=["Punk Rock", "Alternative Rock"],
            year=1977,
            listeners=800_000,
        )
        artist_meta_rows.append([male_solo, "Male", "Person", 1967, "", "", "", "", "", ""])

        _, _, untagged_duo_rid = self._insert_track(
            idx=664,
            artist_name="The White Stripes",
            title="Seven Nation Army",
            genres=["Alternative Rock", "Grunge", "Punk Rock"],
            year=2003,
            listeners=950_000,
        )

        load_editorial_meta(
            self.con,
            EditorialMetaPaths(
                artist_meta=write_csv(self.dir / "female_artist_meta.csv", artist_meta_rows),
                entity_tags=write_csv(self.dir / "female_entity_tags.csv", tag_rows),
            ),
        )
        build_editorial_tracks(self.con, today, set())
        prepare_editorial_views(self.con)

        items = {item.id: item for item in mood_editions(self.con, today)}
        self.assertIn("mood-female-rage", items)
        picked = {t["recordingId"] for t in items["mood-female-rage"].tracks}
        self.assertIn(tagged_rid, picked)
        self.assertIn(riot_rid, picked)
        self.assertNotIn(male_band_rid, picked)
        self.assertNotIn(male_solo_rid, picked)
        self.assertNotIn(untagged_duo_rid, picked)

        women = {item.id: item for item in women_editions(self.con, today)}
        self.assertIn("women-rock", women)
        women_picked = {t["recordingId"] for t in women["women-rock"].tracks}
        self.assertIn(tagged_rid, women_picked)
        self.assertNotIn(male_band_rid, women_picked)
        self.assertNotIn(male_solo_rid, women_picked)
        self.assertNotIn(untagged_duo_rid, women_picked)


if __name__ == "__main__":
    unittest.main()
