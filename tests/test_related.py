import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "aurral_data"))
import related


class RelatedTest(unittest.TestCase):
    def test_listener_overlap_to_ranked_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp, duckdb.connect() as con:
            folder = Path(tmp)
            con.execute("CREATE TABLE plays(user_id BIGINT, mbid VARCHAR, n INT)")
            con.execute("CREATE TABLE catalog(recording UUID, artist INT)")
            for song, artist, listeners in [(1, 1, 4), (2, 2, 4), (3, 2, 3), (4, 2, 3), (5, 3, 2), (6, 4, 3)]:
                mbid = str(UUID(int=song))
                con.execute("INSERT INTO catalog VALUES (?, ?)", [mbid, artist])
                con.execute("INSERT INTO plays SELECT range, ?, 2 FROM range(?)", [mbid, listeners])
            for n in [1, 2]:
                con.execute("COPY (SELECT user_id, mbid, ? AS n FROM plays) TO ? (FORMAT parquet)",
                            [n, str(folder / f"{n}.parquet")])
            related.top_recordings(con, folder, folder)
            with patch.object(related, "BATCH", 2):
                related.score(con, "SELECT * FROM catalog")
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            self.assertEqual(related.snapshot(con, db), 5)
            data, = db.execute("SELECT matches FROM related WHERE recording=?", [UUID(int=1).bytes]).fetchone()
            ids = [UUID(bytes=data[i:i + 16]).int for i in range(0, len(data), 18)]
            self.assertEqual(len(ids), 3)
            self.assertEqual(ids[0], 2)
            self.assertIn(6, ids)
            self.assertEqual(int.from_bytes(data[16:18], 'big'), round(65535 * 4 / 14))
