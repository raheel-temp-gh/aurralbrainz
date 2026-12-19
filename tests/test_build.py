import csv
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import URLError
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "aurral_data"))


def mbid(n: int) -> str:
    return str(UUID(int=n))


class BuildChurnTest(unittest.TestCase):
    def setUp(self):
        import build

        self.build = build
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(build, "work", Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_listener_counts_merge_id_variants_before_counting_distinct_users(self):
        artist = "abcdef12-1234-1234-1234-123456789abc"
        with self.build.connect() as con:
            self.build.counted(con, "artist_stats", "artist", f"""
                SELECT * FROM (VALUES
                    ('{artist}', 1), ('{artist.upper()}', 1),
                    ('{artist.upper()}', 2), ('{artist.replace("-", "")}', 3),
                    ('{mbid(2)}', 1), ('invalid', 4), (NULL, 5)
                ) AS listens(key, user_id)
            """)
            rows = con.execute("SELECT artist::VARCHAR, listeners FROM artist_stats").fetchall()
            self.assertCountEqual(rows, [(artist, 3), (mbid(2), 1)])

    def test_recording_uses_cd_duration_without_changing_the_vinyl_track(self):
        def pressing(n, medium, duration, status="Official"):
            return {
                "id": mbid(n), "status": status, "releasedate": str(1977 + n),
                "media": [{"Position": 1, "Format": medium}],
                "tracks": [{"recordingid": mbid(8), "trackname": "Sad Eyes", "mediumnumber": 1,
                            "durationms": duration}],
            }

        album = {"id": mbid(1), "releases": [
            pressing(2, '12" Vinyl', 191000),
            pressing(3, "CD", 255000),
            pressing(4, "Digital Media", None),
            pressing(5, "Digital Media", 214000, "Bootleg"),
        ]}
        out = {name: mock.Mock() for name in self.build.ALBUM_TABLES}
        with mock.patch.object(self.build, "records", return_value=[album]):
            self.build.stage_albums(Path("albums.jsonl"), out, {})
        out["recordings"].write.assert_called_once()
        self.assertEqual(out["recordings"].write.call_args.args[0]["durationMs"], 255000)
        doc = json.loads(out["album_docs"].write.call_args.args[0]["doc"])
        self.assertEqual(doc["releases"][0]["tracks"][0]["durationMs"], 191000)

    def test_artwork_sources_prefer_canonical_release_and_skip_conflicting_ids(self):
        import catalog_artwork as artwork

        official = {
            "id": mbid(2), "status": "Official", "releasedate": "1980-01-01",
            "artworklinks": ["https://www.deezer.com/album/42"],
        }
        reissue = {
            "id": mbid(3), "status": "Official", "releasedate": "2024-01-01",
            "artworklinks": ["https://www.deezer.com/album/21"],
        }
        group_links = [{"target": "https://www.deezer.com/album/11"}]
        doc = self.build.album_document({
            "id": mbid(1), "releases": [reissue, official], "links": group_links,
        }, {})
        self.assertEqual(artwork.document_sources("album", doc), [artwork.Source("album", "deezer", "42")])
        doc["artworkLinks"].append("https://www.deezer.com/album/21")
        self.assertEqual(artwork.document_sources("album", doc), [])
        self.assertEqual(artwork.document_sources("album", {"links": [
            {"target": "https://www.deezer.com/album/11"},
            {"target": "https://www.deezer.com/album/21"},
        ]}), [])
        self.assertEqual(artwork.document_sources("artist", {"links": [
            {"target": "https://www.deezer.com/artist/323887691"},
            {"target": "https://www.deezer.com/en/artist/399"},
            {"target": "https://www.deezer.com/artist/399"},
        ]}), [
            artwork.Source("artist", "deezer", "399"),
            artwork.Source("artist", "deezer", "323887691"),
        ])

    def test_multi_deezer_artist_picks_highest_fan_count(self):
        import catalog_artwork as artwork

        con = self.build.connect()
        self.addCleanup(con.close)
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE enrichment (mbid TEXT PRIMARY KEY, overview TEXT, images TEXT NOT NULL)")
        db.execute("CREATE TABLE catalog_artwork_checked (mbid TEXT PRIMARY KEY, retry_at INTEGER NOT NULL)")
        con.execute("CREATE TABLE core (id UUID, image VARCHAR, doc VARCHAR)")
        con.execute("CREATE TABLE artist_stats (artist UUID, listeners BIGINT)")
        con.execute("INSERT INTO core VALUES (?, ?, ?)", (mbid(1), "https://assets.fanart.tv/fanart/old.jpg", json.dumps({
            "images": [{"kind": "Poster", "url": "https://assets.fanart.tv/fanart/old.jpg"}],
            "links": [
                {"target": "https://www.deezer.com/artist/323887691"},
                {"target": "https://www.deezer.com/artist/399"},
            ],
        })))
        con.execute("INSERT INTO artist_stats VALUES (?, ?)", (mbid(1), 500000))

        dup_img = "https://cdn-images.dzcdn.net/images/artist/111/1000x1000-000000-80-0-0.jpg"
        real_img = "https://cdn-images.dzcdn.net/images/artist/222/1000x1000-000000-80-0-0.jpg"

        def lookup(source):
            if source.identifier == "399":
                return artwork.artwork_result(source, {"id": 399, "picture_xl": real_img, "nb_fan": 4500000})
            return artwork.artwork_result(source, {"id": 323887691, "picture_xl": dup_img, "nb_fan": 12})

        updates, requested = artwork.collect(con, db, "artist", 5, lookup, lambda _: None)
        self.assertEqual(requested, 2)
        artwork.apply(con, "artist", updates)
        self.assertEqual(con.execute("SELECT image FROM core").fetchone()[0], real_img)

    def test_catalog_artwork_fills_missing_images_and_survives_reingest(self):
        import catalog_artwork as artwork

        con = self.build.connect()
        self.addCleanup(con.close)
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE enrichment (mbid TEXT PRIMARY KEY, overview TEXT, images TEXT NOT NULL)")
        db.execute("CREATE TABLE catalog_artwork_checked (mbid TEXT PRIMARY KEY, retry_at INTEGER NOT NULL)")
        con.execute("CREATE TABLE core (id UUID, image VARCHAR, doc VARCHAR)")
        con.execute("CREATE TABLE artist_stats (artist UUID, listeners BIGINT)")
        con.execute("CREATE TABLE summaries (rg UUID, cover VARCHAR, bootlegOnly BOOLEAN)")
        con.execute("CREATE TABLE album_stats (rg UUID, listeners BIGINT)")
        con.execute("CREATE TABLE album_docs (rg UUID, doc VARCHAR, dirty BOOLEAN)")
        deezer_artist = "https://www.deezer.com/en/artist/12"
        deezer_album = "https://www.deezer.com/en/album/34"
        apple_album = "https://music.apple.com/gb/album/example/56"
        artist_photo = "https://cdn-images.dzcdn.net/images/artist/abc/1000x1000-000000-80-0-0.jpg"
        apple_stem = "https://is1-ssl.mzstatic.com/image/thumb/Music124/v4/art.jpg/"
        archive_cover = "https://coverartarchive.org/release/example/1-1200.jpg"
        con.execute("INSERT INTO core VALUES (?, NULL, ?)", (mbid(1), json.dumps({
            "images": [],
            "links": [{"target": deezer_artist}],
        })))
        for n, cover in [(2, None), (3, archive_cover)]:
            con.execute("INSERT INTO summaries VALUES (?, ?, false)", (mbid(n), cover))
            con.execute("INSERT INTO album_docs VALUES (?, ?, false)", (mbid(n), json.dumps({
                "images": [],
                "links": [{"target": deezer_album}, {"target": apple_album}],
            })))

        def lookup(source):
            if source.kind == "artist":
                return artwork.artwork_url(source, {"id": 12, "picture_xl": artist_photo})
            if source.provider == "deezer":
                raise URLError("offline")
            self.assertEqual(source.country, "gb")
            return artwork.artwork_url(source, {"results": [
                {"collectionId": 57, "wrapperType": "collection", "artworkUrl100": "wrong"},
                {"collectionId": 56, "wrapperType": "collection", "artworkUrl100": apple_stem + "100x100bb.jpg"},
            ]})

        for kind, expected_requests in [("artist", 1), ("album", 2)]:
            updates, requested = artwork.collect(con, db, kind, 3, lookup, lambda _: None)
            self.assertEqual(requested, expected_requests)
            artwork.apply(con, kind, updates)

        self.assertEqual(con.execute("SELECT image FROM core").fetchone()[0], artist_photo)
        apple_cover = apple_stem + "600x600bb.jpg"
        self.assertEqual(con.execute("SELECT cover FROM summaries ORDER BY rg").fetchall(),
                         [(apple_cover,), (archive_cover,)])
        doc, dirty = con.execute("SELECT doc, dirty FROM album_docs WHERE rg = ?", [mbid(2)]).fetchone()
        self.assertEqual(json.loads(doc)["cover"], apple_cover)
        self.assertTrue(dirty)

        with mock.patch.object(self.build.sqlite3, "connect", return_value=db):
            reingested = self.build.Enrichment().apply("album", {"id": mbid(2), "images": []})
        self.assertEqual(self.build.album_cover(self.build.images(reingested["images"])), apple_cover)

        con.execute("UPDATE summaries SET cover = NULL WHERE rg = ?", [mbid(2)])
        updates, requested = artwork.collect(con, db, "album", 3, lookup, lambda _: None)
        self.assertEqual(requested, 0)
        self.assertEqual([row[0] for row in updates], [mbid(2)])

    def test_best_artist_image_prefers_deezer_then_audiodb_wikimedia_fanart(self):
        fanart = {"kind": "Poster", "url": "https://assets.fanart.tv/fanart/music/1.jpg"}
        wiki = {"kind": "Poster", "url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/1.jpg"}
        audiodb = {"kind": "Thumb", "url": "https://r2.theaudiodb.com/images/media/artist/thumb/1.jpg"}
        deezer = {"kind": "Artist", "url": "https://cdn-images.dzcdn.net/images/artist/abc/1000x1000.jpg"}

        self.assertEqual(self.build.best_artist_image([fanart, wiki, audiodb, deezer]), deezer["url"])
        self.assertEqual(self.build.best_artist_image([fanart, wiki, audiodb]), audiodb["url"])
        self.assertEqual(self.build.best_artist_image([fanart, wiki]), wiki["url"])
        self.assertEqual(self.build.best_artist_image([fanart]), fanart["url"])

    def test_shown_buckets_low_listener_counts(self):
        con = self.build.connect()
        try:
            cases = [
                (None, 0),
                (0, 0),
                (1, 0),
                (9, 0),
                (10, 10),
                (49, 10),
                (50, 50),
                (99, 50),
                (100, 100),
                (199, 100),
                (250, 200),
                (1234, 1000),
            ]
            for raw, expected in cases:
                actual = con.execute("SELECT shown(?)", [raw]).fetchone()[0]
                self.assertEqual(actual, expected, f"shown({raw})")
        finally:
            con.close()

    def test_publish_albums_skips_same_bucket_listener_changes(self):
        con = self.build.connect()
        try:
            con.execute(
                'CREATE TABLE album_docs (rg UUID, doc VARCHAR, aliases VARCHAR[], "listeners" BIGINT, "tracks_digest" VARCHAR, "dirty" BOOLEAN DEFAULT true)'
            )
            con.execute("CREATE TABLE album_stats (rg UUID, listeners BIGINT)")
            con.execute(
                "CREATE TABLE recordings (recording UUID, title VARCHAR, rg UUID, durationMs BIGINT, artist UUID, official BOOLEAN)"
            )
            con.execute("CREATE TABLE recording_stats (recording UUID, listeners BIGINT)")
            empty_doc = json.dumps({"id": "", "releases": []})
            rows = [
                (mbid(1), empty_doc, [], 2, None, False),
                (mbid(2), empty_doc, [], 20, None, False),
                (mbid(3), empty_doc, [], 9, None, False),
                (mbid(4), empty_doc, [], 40, None, False),
                (mbid(5), empty_doc, [], 2, None, True),
            ]
            for row in rows:
                con.execute("INSERT INTO album_docs VALUES (?, ?, ?, ?, ?, ?)", list(row))
            stats_rows = [
                (mbid(1), 8),
                (mbid(2), 40),
                (mbid(3), 10),
                (mbid(4), 50),
                (mbid(5), 3),
            ]
            for row in stats_rows:
                con.execute("INSERT INTO album_stats VALUES (?, ?)", list(row))
        finally:
            con.close()

        published = []
        publisher = self.build.Publisher(dry_run=True)
        self.addCleanup(publisher.state.close)
        self.addCleanup(publisher.sample.close)
        orig_add = publisher.add

        def capture(path, document, aliases=()):
            published.append((path, document["listeners"]))
            return orig_add(path, document, aliases)

        publisher.add = capture
        self.build.publish_albums(publisher, None)
        self.assertEqual(
            sorted(published),
            sorted([
                (f"album/{mbid(3)}", 10),
                (f"album/{mbid(4)}", 50),
                (f"album/{mbid(5)}", 0),
            ]),
        )

    def test_changed_album_classifications_finds_additions_removals_and_status_changes(self):
        con = self.build.connect()
        self.addCleanup(con.close)
        con.execute("CREATE TABLE summaries (rg UUID, type VARCHAR, secondaryTypes VARCHAR[], releaseStatuses VARCHAR[])")
        con.executemany("INSERT INTO summaries VALUES (?, ?, ?, ?)", [
            (mbid(1), "Album", [], ["Official"]),
            (mbid(2), "Album", ["Live"], ["Official"]),
            (mbid(3), "Album", [], ["Promotion"]),
            (mbid(4), "Album", ["Compilation", "Live"], ["Bootleg", "Official"]),
            (mbid(5), "EP", [], ["Official"]),
        ])
        snapshot = Path(self.tmp.name) / "classifications.csv"
        with snapshot.open("w", newline="") as file:
            csv.writer(file).writerows([
                (mbid(1), "Album", '["Live"]', '["Official"]'),
                (mbid(2), "Album", '[]', '["Official"]'),
                (mbid(3), "Album", '[]', '["Official", "Promotion"]'),
                (mbid(4), "Album", '["Compilation", "Live"]', '["Bootleg", "Official"]'),
                (mbid(5), "Single", '[]', '["Official"]'),
                (mbid(6), "Album", '[]', '[]'),
            ])
        self.assertEqual(self.build.changed_album_classifications(con, snapshot), {mbid(n) for n in (1, 2, 3, 5, 6)})

    def test_artist_discography_hides_groups_with_only_unofficial_releases(self):
        con = self.build.connect()
        self.addCleanup(con.close)
        for name in ("core", "artist_albums", "summaries", "credits", "recordings"):
            _, columns = self.build.SCHEMAS[name]
            spec = ", ".join(f'"{col}" {kind}' for col, kind in columns.items())
            con.execute(f"CREATE TABLE {name} ({spec})")
        con.execute("CREATE TABLE album_stats (rg UUID, listeners BIGINT)")
        con.execute("CREATE TABLE recording_stats (recording UUID, listeners BIGINT)")
        con.execute('CREATE TABLE neighbours (artist UUID, rank BIGINT, "similar" UUID, name VARCHAR, score DOUBLE)')
        artist = mbid(10)
        cases = [
            (1, [], ["Official"]),
            (2, ["Live"], []),
            (3, [], ["Promotion"]),
            (4, [], ["Bootleg", "Pseudo-Release"]),
            (5, [], ["Official", "Promotion"]),
        ]
        con.executemany("INSERT INTO artist_albums VALUES (?, ?)", [(artist, mbid(n)) for n, _, _ in cases])
        con.executemany("""
            INSERT INTO summaries (rg, type, secondaryTypes, releaseStatuses, bootlegOnly)
            VALUES (?, 'Album', ?, ?, false)
        """, [(mbid(n), types, statuses) for n, types, statuses in cases])
        self.build.artist_pieces(con)
        albums = json.loads(con.execute("SELECT albums FROM piece_albums WHERE artist = ?", [artist]).fetchone()[0])
        self.assertEqual({album["id"]: album["secondaryTypes"] for album in albums}, {
            mbid(1): [], mbid(2): ["Live"], mbid(5): [],
        })

    def test_fresh_feed_preserves_release_statuses_from_album_summaries(self):
        with self.build.connect() as con:
            for name in ("core", "summaries"):
                _, columns = self.build.SCHEMAS[name]
                spec = ", ".join(f'"{col}" {kind}' for col, kind in columns.items())
                con.execute(f"CREATE TABLE {name} ({spec})")
            con.executemany("""
                INSERT INTO summaries (rg, type, secondaryTypes, releaseStatuses, firstReleaseDate, artistIds, bootlegOnly)
                VALUES (?, 'Album', ?, ?, current_date::VARCHAR, [?::UUID], false)
            """, [(mbid(1), ["Live"], ["Official", "Promotion"], mbid(9)), (mbid(2), [], [], mbid(9))])
        publisher = mock.Mock(uploaded=0)
        self.build.publish_fresh(publisher)
        releases = publisher.add.call_args.args[1]["releases"]
        self.assertEqual([(row["id"], row["secondaryTypes"], row["releaseStatuses"]) for row in releases], [
            (mbid(1), ["Live"], ["Official", "Promotion"]), (mbid(2), [], []),
        ])

    def test_piece_similar_rounds_score_to_one_decimal(self):
        con = self.build.connect()
        try:
            for name in ("core", "artist_albums", "summaries", "credits", "recordings"):
                _, columns = self.build.SCHEMAS[name]
                spec = ", ".join(f'"{col}" {kind}' for col, kind in columns.items())
                con.execute(f"CREATE TABLE {name} ({spec})")
            con.execute("CREATE TABLE album_stats (rg UUID, listeners BIGINT)")
            con.execute("CREATE TABLE recording_stats (recording UUID, listeners BIGINT)")
            con.execute('CREATE TABLE neighbours (artist UUID, rank BIGINT, "similar" UUID, name VARCHAR, score DOUBLE)')
            con.execute("INSERT INTO core VALUES (?, 'Seed', NULL, [], '{}')", [mbid(1)])
            con.execute("INSERT INTO core VALUES (?, 'Match', NULL, ['rock'], '{}')", [mbid(2)])
            con.execute("INSERT INTO neighbours VALUES (?, 1, ?, 'Match', 1.26)", [mbid(1), mbid(2)])
            self.build.artist_pieces(con)
            similar = json.loads(con.execute('SELECT "similar" FROM piece_similar').fetchone()[0])
            self.assertEqual(similar[0]["score"], 1.3)
        finally:
            con.close()

    def test_pool_stats_computes_listener_weighted_distributions(self):
        con = self.build.connect()
        try:
            for name in ("core", "summaries"):
                _, columns = self.build.SCHEMAS[name]
                spec = ", ".join(f'"{col}" {kind}' for col, kind in columns.items())
                con.execute(f"CREATE TABLE {name} ({spec})")
            con.execute("CREATE TABLE artist_stats (artist UUID, listeners BIGINT)")
            con.execute("CREATE TABLE album_stats (rg UUID, listeners BIGINT)")
            con.executemany(
                "INSERT INTO core VALUES (?, ?, NULL, ?, '{}')",
                [
                    (mbid(1), "Small", ["Shoegaze", "Dream Pop"]),
                    (mbid(2), "Big", ["Pop"]),
                    (mbid(3), "Tiny", ["Noise"]),
                ],
            )
            con.executemany(
                "INSERT INTO artist_stats VALUES (?, ?)",
                [(mbid(1), 100), (mbid(2), 900), (mbid(3), 5)],
            )
            con.executemany(
                "INSERT INTO summaries (rg, firstReleaseDate, bootlegOnly) VALUES (?, ?, ?)",
                [
                    (mbid(10), "1991-11-04", False),
                    (mbid(11), "2022-05-01", False),
                    (mbid(12), "1994-01-01", True),
                ],
            )
            con.executemany(
                "INSERT INTO album_stats VALUES (?, ?)",
                [(mbid(10), 300), (mbid(11), 700), (mbid(12), 5000)],
            )
            doc = self.build.build_pool_stats(con)
            self.assertEqual(doc["version"], 1)
            self.assertEqual(doc["artists"]["total"], 2)
            self.assertEqual(doc["artists"]["medianListeners"], 900)
            self.assertEqual(
                [(g["key"], g["share"]) for g in doc["genres"]],
                [("pop", 0.9), ("dream-pop", 0.05), ("shoegaze", 0.05)],
            )
            self.assertEqual(
                doc["decades"],
                [{"decade": 1990, "share": 0.3}, {"decade": 2020, "share": 0.7}],
            )
        finally:
            con.close()

    def test_preferred_name_and_album_document_localize_non_latin_and_dedup_credits(self):
        self.assertEqual(self.build.preferred_name("大橋純子", "Junko Ohashi"), ("Junko Ohashi", ["大橋純子"]))
        self.assertEqual(self.build.preferred_name("Björk", "Bjork"), ("Björk", []))
        self.assertEqual(self.build.preferred_name("テレフォン・ナンバー", None, "Telephone Number"), ("Telephone Number", ["テレフォン・ナンバー"]))

        doc = self.build.album_document(
            {
                "id": mbid(100),
                "title": "魔法のレシピ",
                "englishtitle": "Magic Recipe",
                "artistid": mbid(1),
                "artists": [
                    {
                        "id": mbid(1),
                        "artistname": "大橋純子",
                        "englishname": "Junko Ohashi",
                        "sortname": "Ohashi, Junko",
                        "artistaliases": ["Ohashi Junko"],
                    }
                ],
                "releases": [
                    {
                        "id": mbid(200),
                        "status": "Official",
                        "releasedate": "1981-05-25",
                        "tracks": [
                            {
                                "id": mbid(300),
                                "recordingid": mbid(400),
                                "artistid": mbid(1),
                                "trackname": "テレフォン・ナンバー",
                                "recordingname": "Telephone Number",
                                "englishname": "Telephone Number",
                                "trackposition": 1,
                                "mediumnumber": 1,
                                "durationms": 244000,
                                "credits": [{"id": mbid(1), "name": "大橋純子", "join": ""}],
                            },
                            {
                                "id": mbid(301),
                                "recordingid": mbid(401),
                                "artistid": mbid(1),
                                "trackname": "DEAR BREEZE",
                                "recordingname": "DEAR BREEZE",
                                "englishname": None,
                                "trackposition": 2,
                                "mediumnumber": 1,
                                "durationms": 241000,
                                "credits": [
                                    {"id": mbid(1), "name": "大橋純子", "joinPhrase": " & "},
                                    {"id": mbid(2), "name": "オメガトライブ", "joinPhrase": ""},
                                ],
                            },
                            {
                                "id": mbid(302),
                                "recordingid": mbid(402),
                                "artistid": mbid(2),
                                "trackname": "Navigator",
                                "recordingname": "Navigator",
                                "englishname": None,
                                "trackposition": 3,
                                "mediumnumber": 1,
                                "durationms": 250000,
                                "credits": [
                                    {"id": mbid(2), "name": "1986 OMEGA TRIBE", "joinPhrase": ""},
                                ],
                            },
                        ],
                    }
                ],
            },
            {mbid(1): "Junko Ohashi", mbid(2): "Omega Tribe"},
        )
        self.assertEqual(doc["title"], "Magic Recipe")
        self.assertIn("魔法のレシピ", doc["aliases"])
        self.assertEqual(doc["artists"][0]["name"], "Junko Ohashi")
        self.assertIn("大橋純子", doc["artists"][0]["aliases"])
        track = doc["releases"][0]["tracks"][0]
        self.assertEqual(track["title"], "Telephone Number")
        self.assertEqual(track["nativeTitle"], "テレフォン・ナンバー")
        self.assertNotIn("credits", track)
        collab = doc["releases"][0]["tracks"][1]
        self.assertNotIn("nativeTitle", collab)
        self.assertEqual(
            collab["credits"],
            [
                {"id": mbid(1), "name": "Junko Ohashi", "joinPhrase": " & "},
                {"id": mbid(2), "name": "Omega Tribe", "joinPhrase": ""},
            ],
        )
        latin_alias_credit = doc["releases"][0]["tracks"][2]
        self.assertEqual(
            latin_alias_credit["credits"],
            [{"id": mbid(2), "name": "1986 OMEGA TRIBE", "joinPhrase": ""}],
        )

    def test_search_folded_includes_cross_script_aliases_and_skips_latin_only(self):
        import search_index

        jp_folded = search_index.search_folded(
            ("Telephone Number", "Junko Ohashi"),
            (
                ("Telephone Number", ["テレフォン・ナンバー", "Telephone Number"]),
                ("Junko Ohashi", ["大橋 純子", "大橋純子", "Ohashi Junko", "JUNKO OHASHI"]),
            ),
        )
        self.assertIn("テレフォン・ナンバー", jp_folded)
        self.assertIn("テレフォンナンバー", jp_folded)
        self.assertIn("大橋純子", jp_folded)
        self.assertIn("大橋 純子", jp_folded)

        latin_folded = search_index.search_folded(
            ("OK Computer", "Radiohead"),
            (("OK Computer", []), ("Radiohead", ["On a Friday", "Radio Head"])),
        )
        self.assertEqual(latin_folded, "")

    def test_localize_names_updates_duckdb_in_place(self):
        import localize_names

        con = self.build.connect()
        try:
            for name in ("core", "artist_albums", "summaries", "credits", "recordings", "album_docs"):
                _, columns = self.build.SCHEMAS[name]
                spec = ", ".join(f'"{col}" {kind}' for col, kind in columns.items())
                con.execute(f"CREATE TABLE {name} ({spec}{self.build.EXTRA_COLUMNS.get(name, '')})")

            con.execute(
                "INSERT INTO core VALUES (?, ?, NULL, [], ?)",
                (mbid(1), "大橋純子", json.dumps({"id": mbid(1), "name": "大橋純子", "sortName": "Ohashi, Junko", "aliases": []})),
            )
            con.execute("INSERT INTO artist_albums VALUES (?, ?)", (mbid(1), mbid(10)))
            con.execute(
                "INSERT INTO summaries VALUES (?, ?, 'Album', [], ['Official'], '1981-05-25', NULL, NULL, 1, ?, ?, false)",
                (mbid(10), "ティー・フォー・ティアーズ", mbid(1), [mbid(1)]),
            )
            con.execute("INSERT INTO credits VALUES (?, ?)", (mbid(1), mbid(10)))
            con.execute(
                "INSERT INTO recordings VALUES (?, ?, ?, 244000, ?, true)",
                (mbid(20), "テレフォン・ナンバー", mbid(10), mbid(1)),
            )
            album_doc = {
                "id": mbid(10),
                "title": "ティー・フォー・ティアーズ",
                "aliases": [],
                "artists": [{"id": mbid(1), "name": "大橋純子", "aliases": []}],
                "releases": [
                    {
                        "id": mbid(30),
                        "tracks": [
                            {
                                "id": mbid(40),
                                "recordingId": mbid(20),
                                "title": "テレフォン・ナンバー",
                                "artistId": mbid(1),
                                "credits": [{"id": mbid(1), "name": "大橋純子", "join": ""}],
                            }
                        ],
                    }
                ],
            }
            con.execute(
                "INSERT INTO album_docs (rg, doc, aliases, dirty) VALUES (?, ?, [], false)",
                (mbid(10), json.dumps(album_doc, ensure_ascii=False)),
            )

            counts = localize_names.apply_localization(
                con,
                artist_en={mbid(1): "Junko Ohashi"},
                rg_en={mbid(10): "Tea For Tears"},
                rg_aliases={},
                rec_en={mbid(20): "Telephone Number"},
                rec_aliases={},
                rec_latin={},
            )
            self.assertEqual(counts, {"artists": 1, "summaries": 1, "recordings": 1, "album_docs": 1})
            self.assertEqual(con.execute("SELECT name FROM core").fetchone()[0], "Junko Ohashi")
            self.assertEqual(con.execute("SELECT title FROM summaries").fetchone()[0], "Tea For Tears")
            self.assertEqual(con.execute("SELECT title FROM recordings").fetchone()[0], "Telephone Number")
            self.assertIn("テレフォン・ナンバー", con.execute("SELECT aliases FROM recording_aliases").fetchone()[0])
            self.assertIn("ティー・フォー・ティアーズ", con.execute("SELECT aliases FROM album_aliases").fetchone()[0])

            doc_str, dirty = con.execute("SELECT doc, dirty FROM album_docs").fetchone()
            self.assertTrue(dirty)
            updated = json.loads(doc_str)
            self.assertEqual(updated["title"], "Tea For Tears")
            self.assertEqual(updated["artists"][0]["name"], "Junko Ohashi")
            self.assertIn("大橋純子", updated["artists"][0]["aliases"])
            self.assertEqual(updated["releases"][0]["tracks"][0]["title"], "Telephone Number")
            self.assertEqual(updated["releases"][0]["tracks"][0]["nativeTitle"], "テレフォン・ナンバー")
            self.assertNotIn("credits", updated["releases"][0]["tracks"][0])

            con.execute(
                "INSERT INTO core VALUES (?, ?, NULL, [], ?)",
                (mbid(2), "Omega Tribe", json.dumps({"id": mbid(2), "name": "Omega Tribe", "sortName": "Omega Tribe", "aliases": ["オメガトライブ"]})),
            )
            con.execute("INSERT INTO artist_albums VALUES (?, ?)", (mbid(1), mbid(11)))
            con.execute(
                "INSERT INTO summaries VALUES (?, ?, 'Album', [], ['Official'], '1985-07-01', NULL, NULL, 1, ?, ?, false)",
                (mbid(11), "ANOTHER SUMMER", mbid(1), [mbid(1), mbid(2)]),
            )
            con.execute("INSERT INTO credits VALUES (?, ?)", (mbid(1), mbid(11)))
            con.execute("INSERT INTO credits VALUES (?, ?)", (mbid(2), mbid(11)))
            collab_doc = {
                "id": mbid(11),
                "title": "ANOTHER SUMMER",
                "aliases": [],
                "artists": [{"id": mbid(1), "name": "Junko Ohashi", "aliases": ["大橋純子"]}],
                "releases": [
                    {
                        "id": mbid(31),
                        "tracks": [
                            {
                                "id": mbid(41),
                                "recordingId": mbid(21),
                                "title": "DEAR BREEZE",
                                "artistId": mbid(1),
                                "credits": [
                                    {"id": mbid(1), "name": "大橋純子", "joinPhrase": " & "},
                                    {"id": mbid(2), "name": "オメガトライブ", "joinPhrase": ""},
                                ],
                            }
                        ],
                    }
                ],
            }
            con.execute(
                "INSERT INTO album_docs (rg, doc, aliases, dirty) VALUES (?, ?, [], false)",
                (mbid(11), json.dumps(collab_doc, ensure_ascii=False)),
            )
            second_counts = localize_names.apply_localization(
                con,
                artist_en={mbid(1): "Junko Ohashi", mbid(2): "Omega Tribe"},
                rg_en={},
                rg_aliases={},
                rec_en={},
                rec_aliases={},
                rec_latin={},
            )
            self.assertEqual(second_counts["album_docs"], 1)
            collab_str, collab_dirty = con.execute(
                "SELECT doc, dirty FROM album_docs WHERE rg = ?", [mbid(11)]
            ).fetchone()
            self.assertTrue(collab_dirty)
            self.assertEqual(
                json.loads(collab_str)["releases"][0]["tracks"][0]["credits"],
                [
                    {"id": mbid(1), "name": "Junko Ohashi", "joinPhrase": " & "},
                    {"id": mbid(2), "name": "Omega Tribe", "joinPhrase": ""},
                ],
            )
        finally:
            con.close()

    def test_artist_relations_and_album_liner_notes(self):
        rels = self.build.normalize_artist_relations([
            {"id": mbid(2), "name": "Thom Yorke", "relation": "member", "attributes": ["vocals"], "beginYear": 1985},
            {"id": mbid(2), "name": "Thom Yorke", "relation": "member", "attributes": ["guitar"], "ended": True},
            {"id": mbid(3), "name": "Atoms for Peace", "relation": "memberOf"},
            {"id": mbid(4), "name": "Ignored", "relation": "unknown-type"},
        ])
        self.assertEqual(
            rels,
            [
                {"id": mbid(2), "name": "Thom Yorke", "relation": "member", "attributes": ["guitar", "vocals"], "beginYear": 1985},
                {"id": mbid(3), "name": "Atoms for Peace", "relation": "memberOf"},
            ],
        )

        doc = self.build.album_document(
            {
                "id": mbid(100),
                "title": "OK Computer",
                "artistid": mbid(1),
                "artists": [{"id": mbid(1), "artistname": "Radiohead", "sortname": "Radiohead"}],
                "releases": [],
                "recordingCredits": {
                    mbid(50): [
                        {"role": "instrument", "artistId": mbid(2), "artistName": "Jonny Greenwood", "attributes": ["guitar"]},
                        {"role": "producer", "artistId": mbid(3), "artistName": "Nigel Godrich"},
                        {"role": "producer", "artistId": mbid(3), "artistName": "Nigel Godrich", "attributes": ["co"]},
                        {"role": "unsupported", "artistId": mbid(4), "artistName": "Nope"},
                    ]
                },
                "recordingRelations": {
                    mbid(50): {
                        "samples": [
                            {"recordingId": mbid(60), "title": "Airbag Sample", "artistId": mbid(5), "artistName": "Sample Artist"},
                            {"recordingId": mbid(60), "title": "Airbag Sample", "artistId": mbid(5), "artistName": "Sample Artist"},
                        ],
                        "isCover": True,
                    }
                },
            },
            names={},
        )
        self.assertEqual(
            doc["recordingCredits"][mbid(50)],
            [
                {"role": "producer", "artistId": mbid(3), "artistName": "Nigel Godrich", "attributes": ["co"]},
                {"role": "instrument", "artistId": mbid(2), "artistName": "Jonny Greenwood", "attributes": ["guitar"]},
            ],
        )
        self.assertEqual(
            doc["recordingRelations"][mbid(50)],
            {
                "samples": [
                    {"recordingId": mbid(60), "title": "Airbag Sample", "artistId": mbid(5), "artistName": "Sample Artist"}
                ],
                "isCover": True,
            },
        )

        plain = self.build.album_document(
            {"id": mbid(101), "title": "Plain", "artistid": mbid(1), "artists": [], "releases": []},
            names={},
        )
        self.assertNotIn("recordingCredits", plain)
        self.assertNotIn("recordingRelations", plain)


if __name__ == "__main__":
    unittest.main()
