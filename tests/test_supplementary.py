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
        with self.assertRaises(ValueError):
            supplementary.deezer_album_id(1234567890)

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

    @mock.patch.object(supplementary, "resolve_mb_recording", return_value=None)
    @mock.patch.object(supplementary, "resolve_mb_artist", return_value={"id": "6dd245d1-b0f1-4d2e-a8d0-69942111ccd2", "name": "Margot Todd", "type": "Person"})
    @mock.patch.object(supplementary, "resolve_itunes", return_value={
        "source": "itunes", "track_id": 1547367045, "title": "Sos", "artist": "Margot Todd", "artist_id": 42,
        "collection_id": 1547367042, "album": "Sos - Single", "duration_ms": 241860, "cover": None,
        "release_date": "2021-01-15", "genre": "Pop", "track_number": 1,
    })
    @mock.patch.object(supplementary, "resolve_deezer")
    def test_store_non_mb_entry(self, deezer, _itunes, _mb_artist, _mb_rec):
        deezer.return_value = self.fake_deezer()
        entry = supplementary.enrich_into_db(self.db, "Margot Todd", "SOS", "SOS")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["recording_id"], "eeeeeeee-eeee-eeee-eeee-ee1196456962")
        self.assertEqual(entry["album_id"], "bbbbbbbb-bbbb-bbbb-bbbb-bbb197427952")
        self.assertEqual(entry["artist_id"], "6dd245d1-b0f1-4d2e-a8d0-69942111ccd2")
        track = self.db.execute("SELECT title, title_key, artist_name, listeners FROM tracks").fetchone()
        self.assertEqual(track, ("SOS", "sos", "Margot Todd", 0))
        album = self.db.execute("SELECT id, title, type, artist_name FROM albums").fetchone()
        self.assertEqual(album, ("bbbbbbbb-bbbb-bbbb-bbbb-bbb197427952", "SOS", "Single", "Margot Todd"))
        doc = self.db.execute("SELECT doc FROM album_docs WHERE id = ?", ("bbbbbbbb-bbbb-bbbb-bbbb-bbb197427952",)).fetchone()[0]
        self.assertIn('"recordingId":"eeeeeeee-eeee-eeee-eeee-ee1196456962"', doc)
        self.assertIn('"Honeybee Music"', doc)
        ids = dict((row[0], row[1:]) for row in self.db.execute("SELECT key, recording, album, artist FROM ids"))
        self.assertIn("isrc:USXB22100001", ids)
        self.assertIn("deezer-album:197427952", ids)
        self.assertEqual(ids["isrc:USXB22100001"][0], bytes.fromhex("eeeeeeeeeeeeeeeeeeeeee1196456962"))

    @mock.patch.object(supplementary, "resolve_mb_recording", return_value={
        "source": "musicbrainz", "id": "f2a88fff-8264-4515-8e3f-0385b18720c4", "title": "All I Want (For Christmas)",
        "artist_id": "049049a3-267e-47b3-98b8-54d76120a600", "duration_ms": 167674,
        "release_group": {"id": "5d0d0136-0000-0000-0000-000000000000", "title": "Top Christmas Pop Hits", "type": "Album"},
        "listeners": 0,
    })
    @mock.patch.object(supplementary, "resolve_mb_artist", return_value={"id": "049049a3-267e-47b3-98b8-54d76120a600", "name": "Zoe Wees", "type": "Person"})
    @mock.patch.object(supplementary, "resolve_itunes", return_value=None)
    @mock.patch.object(supplementary, "resolve_deezer")
    def test_mb_recording_keeps_real_mbid_and_synthetic_album(self, deezer, _itunes, _mb_artist, _mb_rec):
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


if __name__ == "__main__":
    unittest.main()
