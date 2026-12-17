import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "aurral_data"))

import supplementary


class SyntheticIdTest(unittest.TestCase):
    def test_deezer_ids_match_aurral_pattern(self):
        self.assertEqual(
            supplementary.deezer_recording_id(2469941485),
            "eeeeeeee-eeee-eeee-eeee-ee2469941485",
        )
        self.assertEqual(
            supplementary.deezer_album_id(492310005),
            "bbbbbbbb-bbbb-bbbb-bbbb-bbb492310005",
        )
        self.assertEqual(
            supplementary.deezer_release_id(492310005),
            "dddddddd-dddd-dddd-dddd-ddd492310005",
        )
        self.assertEqual(
            supplementary.deezer_track_id(2469941485),
            "cccccccc-cccc-cccc-cccc-cc2469941485",
        )
        self.assertEqual(
            supplementary.deezer_artist_id(70217372),
            "aaaaaaaa-aaaa-aaaa-aaaa-aaa070217372",
        )

    def test_itunes_ids_and_validation(self):
        self.assertEqual(
            supplementary.itunes_recording_id(1707227412),
            "ffffffff-ffff-ffff-ffff-ff1707227412",
        )
        self.assertEqual(
            supplementary.itunes_album_id(1707227292),
            "fbfbfbfb-fbfb-fbfb-fbfb-fb1707227292",
        )
        self.assertEqual(
            supplementary.itunes_artist_id(1234),
            "fafafafa-fafa-fafa-fafa-fa0000001234",
        )
        self.assertEqual(
            supplementary.deezer_album_id(1234567890),
            "bbbbbbbb-bbbb-bbbb-bbbb-bb1234567890",
        )
        self.assertEqual(supplementary.deezer_album_source_id("bbbbbbbb-bbbb-bbbb-bbbb-bb1234567890"), 1234567890)
        self.assertEqual(supplementary.deezer_album_source_id("bbbbbbbb-bbbb-bbbb-bbbb-bbb492310005"), 492310005)
        with self.assertRaises(ValueError):
            supplementary.deezer_album_id(12345678901)

    def test_fold_key_matches_search_index(self):
        self.assertEqual(supplementary.fold_key("All I Want (For Christmas)"), "alliwantforchristmas")
        self.assertEqual(supplementary.fold_key("SOS"), "sos")
        self.assertEqual(supplementary.folded_tokens("All I Want (For Christmas)", "Zoe Wees"), "for christmas")


class EnrichStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = supplementary.open_db(Path(self.tmp.name) / "supplementary.sqlite")
        self.addCleanup(self.db.close)

    def fake_deezer(self):
        return {
            "source": "deezer",
            "track_id": 1196456962,
            "title": "SOS",
            "artist": "Margot Todd",
            "artist_id": 52631942,
            "album_id": 197427952,
            "album": "SOS",
            "duration_ms": 241000,
            "isrc": "USXB22100001",
            "cover": "https://cdn-images.dzcdn.net/images/cover/x/1000x1000.jpg",
            "release_date": "2021-01-15",
            "label": "Honeybee Music",
            "upc": "123",
            "genre": "Pop",
            "record_type": "single",
            "track_number": 1,
        }

    @mock.patch.object(supplementary, "resolve_deezer_album", side_effect=RuntimeError("offline"))
    @mock.patch.object(supplementary, "resolve_mb_recording", return_value=None)
    @mock.patch.object(supplementary, "resolve_mb_artist", return_value={"id": "6dd245d1-b0f1-4d2e-a8d0-69942111ccd2", "name": "Margot Todd", "type": "Person"})
    @mock.patch.object(supplementary, "resolve_itunes", return_value={
        "source": "itunes", "track_id": 1547367045, "title": "Sos", "artist": "Margot Todd", "artist_id": 42,
        "collection_id": 1547367042, "album": "Sos - Single", "duration_ms": 241860, "cover": None,
        "release_date": "2021-01-15", "genre": "Pop", "track_number": 1,
    })
    @mock.patch.object(supplementary, "resolve_deezer")
    def test_store_non_mb_entry(self, deezer, _itunes, _mb_artist, _mb_rec, _album):
        deezer.return_value = self.fake_deezer()
        entry = supplementary.enrich_into_db(self.db, "Margot Todd", "SOS", "SOS")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["recording_id"], "eeeeeeee-eeee-eeee-eeee-ee1196456962")
        self.assertEqual(entry["album_id"], "bbbbbbbb-bbbb-bbbb-bbbb-bbb197427952")
        self.assertEqual(entry["artist_id"], "6dd245d1-b0f1-4d2e-a8d0-69942111ccd2")
        track = self.db.execute("SELECT title, title_key, artist_name, listeners FROM tracks").fetchone()
        self.assertEqual(tuple(track), ("SOS", "sos", "Margot Todd", 0))
        album = self.db.execute("SELECT id, title, type, artist_name FROM albums").fetchone()
        self.assertEqual(tuple(album), ("bbbbbbbb-bbbb-bbbb-bbbb-bbb197427952", "SOS", "Single", "Margot Todd"))
        doc = self.db.execute("SELECT doc FROM album_docs WHERE id = ?", ("bbbbbbbb-bbbb-bbbb-bbbb-bbb197427952",)).fetchone()[0]
        self.assertIn('"recordingId":"eeeeeeee-eeee-eeee-eeee-ee1196456962"', doc)
        self.assertIn('"Honeybee Music"', doc)
        ids = dict((row[0], row[1:]) for row in self.db.execute("SELECT key, recording, album, artist FROM ids"))
        self.assertIn("isrc:USXB22100001", ids)
        self.assertIn("deezer-album:197427952", ids)
        self.assertEqual(ids["isrc:USXB22100001"][0], bytes.fromhex("eeeeeeeeeeeeeeeeeeeeee1196456962"))

    @mock.patch.object(supplementary, "resolve_deezer_album", side_effect=RuntimeError("offline"))
    @mock.patch.object(supplementary, "resolve_mb_recording", return_value={
        "source": "musicbrainz", "id": "f2a88fff-8264-4515-8e3f-0385b18720c4", "title": "All I Want (For Christmas)",
        "artist_id": "049049a3-267e-47b3-98b8-54d76120a600", "duration_ms": 167674,
        "release_group": {"id": "5d0d0136-0000-0000-0000-000000000000", "title": "Top Christmas Pop Hits", "type": "Album"},
        "listeners": 0,
    })
    @mock.patch.object(supplementary, "resolve_mb_artist", return_value={"id": "049049a3-267e-47b3-98b8-54d76120a600", "name": "Zoe Wees", "type": "Person"})
    @mock.patch.object(supplementary, "resolve_itunes", return_value=None)
    @mock.patch.object(supplementary, "resolve_deezer")
    def test_mb_recording_keeps_real_mbid_and_synthetic_album(self, deezer, _itunes, _mb_artist, _mb_rec, _album):
        deezer.return_value = {
            **self.fake_deezer(),
            "track_id": 2469941485,
            "title": "All I Want (For Christmas)",
            "artist": "Zoe Wees",
            "artist_id": 70217372,
            "album_id": 492310005,
            "album": "All I Want (For Christmas)",
            "isrc": "GBUM72207069",
        }
        entry = supplementary.enrich_into_db(self.db, "Zoe Wees", "All I Want (For Christmas)", "All I Want (For Christmas)")
        self.assertEqual(entry["recording_id"], "f2a88fff-8264-4515-8e3f-0385b18720c4")
        self.assertEqual(entry["album_id"], "bbbbbbbb-bbbb-bbbb-bbbb-bbb492310005")
        self.assertEqual(entry["sources"], ["musicbrainz", "deezer"])
        self.assertFalse(entry["synthetic_artist"])

    @mock.patch.object(supplementary, "resolve_itunes", return_value=None)
    @mock.patch.object(supplementary, "resolve_mb_artist", return_value={"id": "48ba0966-afe1-4d64-bfe8-7a9e1066c50f", "name": "Ashok Khosla", "type": "Person"})
    @mock.patch.object(supplementary, "resolve_mb_recording", return_value=None)
    @mock.patch.object(supplementary, "resolve_deezer")
    @mock.patch.object(supplementary, "resolve_deezer_album")
    def test_enrich_track_stores_full_album_tracklist(self, album_mock, deezer, _mb_rec, _mb_artist, _itunes):
        deezer.return_value = {
            **self.fake_deezer(),
            "track_id": 7292267,
            "title": "Koi Deewar Se (Album Version)",
            "artist": "Ashok Khosla",
            "artist_id": 116628,
            "album_id": 673084,
            "album": "Aftaab",
            "isrc": "INUM70501774",
            "release_date": "1985-01-01",
            "label": "Universal Music India Pvt Ltd.",
        }
        album_mock.return_value = {
            "source": "deezer", "source_id": 673084,
            "album_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbb000673084",
            "title": "Aftaab", "artist_id": 116628, "artist_name": "Ashok Khosla",
            "record_type": "album", "release_date": "1985-01-01",
            "label": "Universal Music India Pvt Ltd.", "upc": "602498247099",
            "cover": "https://cdn-images.dzcdn.net/images/cover/c/1000x1000.jpg",
            "genre": None, "nb_tracks": 3,
            "tracks": [
                {"track_id": 7292264, "title": "Mile Kisise Nazar To", "artist_id": 116628, "artist_name": "Ashok Khosla", "duration_ms": 430000, "isrc": "INUM70501775", "track_position": 1, "disk_number": 1},
                {"track_id": 7292267, "title": "Koi Deewar Se (Album Version)", "artist_id": 116628, "artist_name": "Ashok Khosla", "duration_ms": 392000, "isrc": "INUM70501774", "track_position": 2, "disk_number": 1},
                {"track_id": 7292268, "title": "Sab Hath Chhudaye", "artist_id": 116628, "artist_name": "Ashok Khosla", "duration_ms": 405000, "isrc": "INUM70501776", "track_position": 3, "disk_number": 1},
            ],
        }
        entry = supplementary.enrich_into_db(self.db, "Ashok Khosla", "Koi Deewar Se", "Aftaab")
        self.assertEqual(entry["recording_id"], "eeeeeeee-eeee-eeee-eeee-ee0007292267")
        self.assertEqual(entry["album_track_count"], 3)
        tracks = [tuple(row) for row in self.db.execute("SELECT id, title FROM tracks ORDER BY id").fetchall()]
        self.assertEqual(len(tracks), 3)
        self.assertIn(("eeeeeeee-eeee-eeee-eeee-ee0007292264", "Mile Kisise Nazar To"), tracks)
        doc = json.loads(self.db.execute("SELECT doc FROM album_docs WHERE id = ?", ("bbbbbbbb-bbbb-bbbb-bbbb-bbb000673084",)).fetchone()[0])
        self.assertEqual(len(doc["releases"][0]["tracks"]), 3)
        self.assertEqual(doc["releases"][0]["tracks"][1]["recordingId"], entry["recording_id"])
        source = tuple(self.db.execute("SELECT track_count, complete FROM album_sources WHERE album_id = ?", ("bbbbbbbb-bbbb-bbbb-bbbb-bbb000673084",)).fetchone())
        self.assertEqual(source, (3, 1))
        isrc_rows = self.db.execute("SELECT key FROM ids WHERE key LIKE 'isrc:%'").fetchall()
        self.assertEqual(len(isrc_rows), 3)

    @mock.patch.object(supplementary, "resolve_deezer_album")
    def test_backfill_upgrades_single_track_album(self, album_mock):
        supplementary.store_entry(self.db, {
            "recording_id": "eeeeeeee-eeee-eeee-eeee-ee0007292267",
            "title": "Koi Deewar Se (Album Version)",
            "artist_id": "48ba0966-afe1-4d64-bfe8-7a9e1066c50f",
            "artist_name": "Ashok Khosla",
            "album_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbb000673084",
            "album_title": "Aftaab", "album_type": "Album", "cover": None,
            "duration_ms": 392000, "release_date": "1985-01-01", "genre": None, "label": None,
            "synthetic_artist": False, "has_synthetic_album": True,
            "sources": ["deezer"], "isrc": "INUM70501774",
            "deezer_track_id": 7292267, "deezer_album_id": 673084, "deezer_artist_id": 116628,
            "itunes_track_id": None, "itunes_collection_id": None, "itunes_artist_id": None,
            "mb_recording": None,
        })
        album_mock.return_value = {
            "source": "deezer", "source_id": 673084,
            "album_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbb000673084",
            "title": "Aftaab", "artist_id": 116628, "artist_name": "Ashok Khosla",
            "record_type": "album", "release_date": "1985-01-01", "label": None, "upc": None,
            "cover": None, "genre": None, "nb_tracks": 2,
            "tracks": [
                {"track_id": 7292267, "title": "Koi Deewar Se (Album Version)", "artist_id": 116628, "artist_name": "Ashok Khosla", "duration_ms": 392000, "isrc": "INUM70501774", "track_position": 1, "disk_number": 1},
                {"track_id": 7292268, "title": "Sab Hath Chhudaye", "artist_id": 116628, "artist_name": "Ashok Khosla", "duration_ms": 405000, "isrc": "INUM70501776", "track_position": 2, "disk_number": 1},
            ],
        }
        results = supplementary.backfill_albums(self.db, delay=0)
        self.assertEqual(results[0]["track_count"], 2)
        self.assertEqual(self.db.execute("SELECT count(*) FROM tracks").fetchone()[0], 2)
        self.assertEqual(self.db.execute("SELECT id FROM tracks WHERE title LIKE 'Koi Deewar%'").fetchone()[0], "eeeeeeee-eeee-eeee-eeee-ee0007292267")

    def test_apply_to_origin_dir_merges_rows_and_docs(self):
        supplementary.store_entry(self.db, {
            "recording_id": "ffffffff-ffff-ffff-ffff-ff0000000001",
            "title": "Beacons",
            "artist_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaa000000001",
            "artist_name": "Nik Ammar",
            "album_id": "bbbbbbbb-bbbb-bbbb-bbbb-bbb000000001",
            "album_title": "Epic Pop 3",
            "album_type": "Album",
            "cover": None,
            "duration_ms": 199141,
            "release_date": "2016-03-17",
            "genre": None,
            "label": None,
            "synthetic_artist": True,
            "has_synthetic_album": True,
            "sources": ["itunes"],
            "isrc": None,
            "deezer_track_id": None,
            "deezer_album_id": None,
            "deezer_artist_id": None,
            "itunes_track_id": 1757917479,
            "itunes_collection_id": 1757915638,
            "itunes_artist_id": 1,
            "mb_recording": None,
        })
        origin = Path(self.tmp.name) / "origin"
        origin.mkdir()
        docs = sqlite3.connect(origin / "docs.sqlite")
        docs.executescript("""
            CREATE TABLE meta (key TEXT PRIMARY KEY, value BLOB NOT NULL);
            CREATE TABLE docs (key TEXT PRIMARY KEY, body BLOB NOT NULL, codec INTEGER NOT NULL, etag TEXT NOT NULL);
            CREATE TABLE aliases (alias TEXT PRIMARY KEY, target TEXT NOT NULL);
        """)
        docs.commit()
        docs.close()
        tracks = sqlite3.connect(origin / "tracks.sqlite")
        tracks.executescript("""
            CREATE TABLE tracks (
                rowid INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE, title TEXT NOT NULL, title_key TEXT NOT NULL,
                artist_id TEXT, artist_name TEXT NOT NULL DEFAULT '', album_id TEXT, album_title TEXT NOT NULL DEFAULT '',
                cover TEXT, duration_ms INTEGER, folded TEXT NOT NULL DEFAULT '', listeners INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE ids (key TEXT PRIMARY KEY, recording BLOB, album BLOB, artist BLOB NOT NULL) WITHOUT ROWID;
        """)
        tracks.commit()
        tracks.close()
        counts = supplementary.apply_to_origin_dir(self.db_path(), origin)
        self.assertEqual(counts["tracks"]["inserted"], 1)
        tracks = sqlite3.connect(origin / "tracks.sqlite")
        self.assertEqual(tracks.execute("SELECT count(*) FROM tracks").fetchone()[0], 1)
        docs = sqlite3.connect(origin / "docs.sqlite")
        keys = {row[0] for row in docs.execute("SELECT key FROM docs")}
        self.assertIn("v1/album/bbbbbbbb-bbbb-bbbb-bbbb-bbb000000001", keys)
        self.assertIn("v1/artist/aaaaaaaa-aaaa-aaaa-aaaa-aaa000000001", keys)

    def db_path(self):
        return Path(self.tmp.name) / "supplementary.sqlite"


class CleanupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db_path = Path(self.tmp.name) / "supplementary.sqlite"
        db = supplementary.open_db(self.db_path)
        track_id = "eeeeeeee-eeee-eeee-eeee-ee0000000001"
        album_id = "bbbbbbbb-bbbb-bbbb-bbbb-bbb000000001"
        artist_id = "aaaaaaaa-aaaa-aaaa-aaaa-aaa000000001"
        db.execute(
            "INSERT INTO artists (id, name, name_key, sort_name, folded) VALUES (?, ?, ?, ?, ?)",
            (artist_id, "Junk Artist", "junkartist", "Junk Artist", ""),
        )
        db.execute("INSERT INTO artist_docs (id, doc) VALUES (?, ?)", (artist_id, "{}"))
        db.execute(
            "INSERT INTO albums (id, title, title_key, artist_id, artist_name) VALUES (?, ?, ?, ?, ?)",
            (album_id, "Junk Album", "junkalbum", artist_id, "Junk Artist"),
        )
        db.execute("INSERT INTO album_docs (id, doc) VALUES (?, ?)", (album_id, "{}"))
        db.execute(
            "INSERT INTO album_sources (album_id, source, track_count, complete, updated_at) VALUES (?, ?, 1, 1, 1)",
            (album_id, "deezer"),
        )
        db.execute(
            "INSERT INTO tracks (id, title, title_key, artist_id, artist_name, album_id, album_title) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (track_id, "Junk Track", "junktrack", artist_id, "Junk Artist", album_id, "Junk Album"),
        )
        db.execute(
            "INSERT INTO track_sources (recording_id, artist, title, album, sources, updated_at) VALUES (?, ?, ?, ?, ?, 1)",
            (track_id, "Junk Artist", "Junk Track", "Junk Album", '{"sources":["deezer"]}'),
        )
        db.execute(
            "INSERT INTO ids (key, recording, album, artist) VALUES (?, ?, ?, ?)",
            (
                "isrc:USXB22100001",
                supplementary._uuid_blob(track_id),
                supplementary._uuid_blob(album_id),
                supplementary._uuid_blob(artist_id),
            ),
        )
        db.execute("INSERT INTO enrichment_cache (query_key, resolved, expires_at) VALUES (?, 1, 9999999999)", ("tracks:junk:",))
        db.commit()
        db.close()

    def test_backup_and_transactional_cleanup_of_album(self):
        backup = Path(self.tmp.name) / "supplementary.sqlite.pre-cleanup.bak"
        db = supplementary.open_db(self.db_path)
        self.addCleanup(db.close)
        album_id = "bbbbbbbb-bbbb-bbbb-bbbb-bbb000000001"
        summary = supplementary.cleanup_entries(
            db,
            album_ids=[album_id],
            cache_keys=["tracks:junk:"],
            backup_path=backup,
        )
        self.assertTrue(backup.exists())
        self.assertEqual(summary["deleted"]["tracks"], 1)
        self.assertEqual(summary["deleted"]["albums"], 1)
        self.assertEqual(summary["deleted"]["artists"], 0)
        self.assertEqual(summary["deleted"]["ids"], 1)
        self.assertEqual(summary["deleted"]["enrichment_cache"], 1)
        for table in ("albums", "album_docs", "album_sources", "tracks", "track_sources", "ids", "enrichment_cache"):
            self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0, table)
        self.assertEqual(db.execute("SELECT count(*) FROM artists").fetchone()[0], 1)
        backup_db = sqlite3.connect(backup)
        self.assertEqual(backup_db.execute("SELECT count(*) FROM tracks").fetchone()[0], 1)
        backup_db.close()

    def test_dry_run_leaves_database_untouched(self):
        db = supplementary.open_db(self.db_path)
        self.addCleanup(db.close)
        summary = supplementary.cleanup_entries(
            db,
            artist_names=["Junk Artist"],
            dry_run=True,
        )
        self.assertTrue(summary["dry_run"])
        self.assertEqual(summary["targets"]["tracks"], ["eeeeeeee-eeee-eeee-eeee-ee0000000001"])
        self.assertEqual(db.execute("SELECT count(*) FROM artists").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT count(*) FROM tracks").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
