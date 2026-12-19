import io
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from uuid import UUID

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "aurral_data"))


def mbid(n: int) -> str:
    return str(UUID(int=n))


class CanonicalRedirectsTest(unittest.TestCase):
    def setUp(self):
        import build
        import canonical
        import songs

        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.patches = [
            mock.patch.object(build, "root", self.root),
            mock.patch.object(build, "work", self.work),
        ]
        for patcher in self.patches:
            patcher.start()
        self.build = build
        self.canonical = canonical
        self.songs = songs

    def tearDown(self):
        for patcher in reversed(self.patches):
            patcher.stop()
        self.tmp.cleanup()

    def test_ingests_csvs_and_tar_archive_and_collapses_listen_counts(self):
        canon_rec = mbid(10)
        remaster_rec = mbid(11)
        canon_rel = mbid(20)
        reissue_rel = mbid(21)
        rg = mbid(30)
        artist = mbid(40)

        rec_csv = (
            "recording_mbid,canonical_recording_mbid,canonical_release_mbid\n"
            f"{remaster_rec},{canon_rec},{canon_rel}\n"
            f"{canon_rec},{canon_rec},{canon_rel}\n"
            "not-a-uuid,still-bad,\n"
        ).encode()
        rel_csv = (
            "release_mbid,canonical_release_mbid,release_group_mbid\n"
            f"{reissue_rel},{canon_rel},{rg}\n"
        ).encode()

        archive_path = self.root / "musicbrainz-canonical-dump-test.tar"
        with tarfile.open(archive_path, "w") as tar:
            for name, payload in (
                ("canonical/canonical_recording_redirect.csv", rec_csv),
                ("canonical/canonical_release_redirect.csv", rel_csv),
            ):
                info = tarfile.TarInfo(name=name)
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))

        lb_rec_dir = self.root / "lb" / "recording"
        lb_rel_dir = self.root / "lb" / "release"
        lab_dir = self.root / "lab"
        ua_dir = lab_dir / "reduced" / "user_artist"
        for d in (lb_rec_dir, lb_rel_dir, ua_dir):
            d.mkdir(parents=True, exist_ok=True)

        con = self.build.connect()
        try:
            counts = self.canonical.ingest_canonical(con, archive_path)
            self.assertEqual(counts, {"recordings": 1, "releases": 1})

            con.execute("CREATE TABLE releases (release UUID, rg UUID)")
            con.execute("INSERT INTO releases VALUES (?, ?)", [canon_rel, rg])

            con.execute(
                f"COPY (SELECT '{canon_rec}' AS mbid, 1 AS user_id UNION ALL SELECT '{remaster_rec}', 2 UNION ALL SELECT '{remaster_rec}', 1) "
                f"TO '{lb_rec_dir / 'part.parquet'}' (FORMAT parquet)"
            )
            con.execute(
                f"COPY (SELECT '{reissue_rel}' AS mbid, 1 AS user_id UNION ALL SELECT '{canon_rel}', 2) "
                f"TO '{lb_rel_dir / 'part.parquet'}' (FORMAT parquet)"
            )
            con.execute(
                f"COPY (SELECT '{artist}' AS mbid, 1 AS user_id) TO '{ua_dir / 'part.parquet'}' (FORMAT parquet)"
            )
            con.execute(
                f"COPY (SELECT '{artist}' AS artist, 1 AS rank, '{mbid(41)}' AS \"similar\", 'Other' AS name, 1.0 AS score) "
                f"TO '{self.root / 'similar.parquet'}' (FORMAT parquet)"
            )
        finally:
            con.close()

        self.build.stats(lab_dir)

        con = self.build.connect()
        try:
            rec_rows = con.execute("SELECT recording::VARCHAR, listeners FROM recording_stats").fetchall()
            self.assertEqual(rec_rows, [(canon_rec, 2)])
            alb_rows = con.execute("SELECT rg::VARCHAR, listeners FROM album_stats").fetchall()
            self.assertEqual(alb_rows, [(rg, 2)])

            con.execute(
                "CREATE TABLE summaries (rg UUID, title VARCHAR, type VARCHAR, secondaryTypes VARCHAR[], "
                "releaseStatuses VARCHAR[], firstReleaseDate VARCHAR, rating STRUCT(count BIGINT, value DOUBLE), "
                "cover VARCHAR, trackCount BIGINT, artistId UUID, artistIds UUID[], bootlegOnly BOOLEAN)"
            )
            con.execute(
                "INSERT INTO summaries VALUES (?, 'Album', 'Album', [], ['Official'], '1997-01-01', NULL, NULL, 10, ?, [?], false)",
                [rg, artist, artist],
            )
            con.execute(
                "CREATE TABLE recordings (recording UUID, title VARCHAR, rg UUID, durationMs BIGINT, artist UUID, official BOOLEAN)"
            )
            con.execute(
                "INSERT INTO recordings VALUES (?, 'Let Down', ?, 299000, ?, true), (?, 'Let Down', ?, 299000, ?, true)",
                [remaster_rec, rg, artist, canon_rec, rg, artist],
            )
            picked = con.execute(
                f"SELECT recording::VARCHAR, listeners FROM ({self.songs.songs(use_canonical=True)})"
            ).fetchall()
            self.assertEqual(picked, [(canon_rec, 2)])
        finally:
            con.close()

    def test_latest_dump_url_discovers_latest_zst_archive(self):
        root_html = '<a href="musicbrainz-canonical-dump-20260101/">a</a><a href="musicbrainz-canonical-dump-20260201/">b</a>'
        dir_html = '<a href="musicbrainz-canonical-dump-20260201.tar.zst">z</a><a href="musicbrainz-canonical-dump-20260201.tar.gz">g</a>'
        with mock.patch.object(self.canonical, "_fetch_text", side_effect=[root_html, dir_html]):
            url = self.canonical.latest_dump_url("https://example.org/canonical/")
        self.assertEqual(
            url,
            "https://example.org/canonical/musicbrainz-canonical-dump-20260201/musicbrainz-canonical-dump-20260201.tar.zst",
        )


if __name__ == "__main__":
    unittest.main()
