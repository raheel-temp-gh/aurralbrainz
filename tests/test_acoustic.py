import json
import sys
import tarfile
import tempfile
import unittest
from datetime import date
from pathlib import Path
from uuid import UUID

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "aurral_data"))

import duckdb

from acoustic import AUDIO_DIMS, energy_valence, score_audio_for_moods
from acoustic.diffuse import diffuse_audio
from acoustic.ingest_ab import ingest_sources, parse_submission
from acoustic.publish_hints import build_snapshot, pack_features
from editorial_tracks import load_recording_audio, playlist_energy_valence, sequence_tracks


def uid(n: int) -> str:
    return str(UUID(int=n))


def make_ab_json(mbid: str, scores: dict[str, float]) -> dict:
    return {
        "metadata": {"tags": {"musicbrainz_recordingid": [mbid]}},
        "highlevel": {
            "danceability": {"all": {"danceable": scores.get("danceable", 0.5)}},
            "mood_acoustic": {"all": {"acoustic": scores.get("acoustic", 0.5)}},
            "mood_aggressive": {"all": {"aggressive": scores.get("aggressive", 0.1)}},
            "mood_electronic": {"all": {"electronic": scores.get("electronic", 0.5)}},
            "mood_happy": {"all": {"happy": scores.get("happy", 0.5)}},
            "mood_party": {"all": {"party": scores.get("party", 0.4)}},
            "mood_relaxed": {"all": {"relaxed": scores.get("relaxed", 0.5)}},
            "mood_sad": {"all": {"sad": scores.get("sad", 0.3)}},
            "voice_instrumental": {"all": {"instrumental": scores.get("instrumental", 0.2)}},
            "timbre": {"all": {"bright": scores.get("bright", 0.5)}},
        },
    }


class AcousticPipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_ingest_averages_multiple_submissions_across_tar_archives(self):
        r1 = uid(1)
        r2 = uid(2)
        src1 = self.dir / "shard1.tar.gz"
        src2 = self.dir / "shard2.tar.gz"

        def write_tar(path: Path, entries: list[tuple[str, dict]]):
            with tarfile.open(path, "w:gz") as tar:
                for name, payload in entries:
                    raw = json.dumps(payload).encode("utf-8")
                    tmp_file = self.dir / name
                    tmp_file.write_bytes(raw)
                    tar.add(tmp_file, arcname=name)
                    tmp_file.unlink()

        write_tar(src1, [
            (f"{r1}-0.json", make_ab_json(r1, {"relaxed": 0.8, "aggressive": 0.05, "acoustic": 0.9})),
            ("bad.json", {"highlevel": {}}),
        ])
        write_tar(src2, [
            (f"{r1}-1.json", make_ab_json(r1, {"relaxed": 0.6, "aggressive": 0.15, "acoustic": 0.7})),
            (f"{r2}-0.json", make_ab_json(r2, {"relaxed": 0.1, "aggressive": 0.95, "danceable": 0.85, "party": 0.8})),
        ])

        out = self.dir / "ab_moods.parquet"
        count = ingest_sources([src1, src2], out, self.dir / "tmp")
        self.assertEqual(count, 2)

        vectors = load_recording_audio(out)
        self.assertAlmostEqual(vectors[r1][6], 0.7, places=4)
        self.assertAlmostEqual(vectors[r1][1], 0.8, places=4)
        self.assertAlmostEqual(vectors[r2][2], 0.95, places=4)
        self.assertGreater(score_audio_for_moods(vectors[r1], ("chill", "acoustic")), 0.4)
        self.assertGreater(score_audio_for_moods(vectors[r2], ("workout", "aggressive")), 0.5)
        self.assertLess(score_audio_for_moods(vectors[r2], ("sleep",)), -0.3)

    def test_graph_diffusion_propagates_vectors_to_unlabeled_new_releases(self):
        chill_1, chill_2, new_chill = uid(10), uid(11), uid(12)
        hype_1, new_hype, isolated, off_graph = uid(20), uid(21), uid(30), uid(40)

        ab_path = self.dir / "ab.parquet"
        edges_path = self.dir / "edges.parquet"
        out_path = self.dir / "recording_audio.parquet"

        con = duckdb.connect(":memory:")
        cols = ", ".join(f"{dim} FLOAT" for dim in AUDIO_DIMS)
        con.execute(f"CREATE TABLE ab (recording UUID, {cols})")
        con.execute(
            "INSERT INTO ab VALUES (?::UUID, 0.2, 0.85, 0.05, 0.1, 0.35, 0.1, 0.9, 0.4, 0.6, 0.3)",
            [chill_1],
        )
        con.execute(
            "INSERT INTO ab VALUES (?::UUID, 0.25, 0.8, 0.08, 0.15, 0.4, 0.12, 0.85, 0.35, 0.5, 0.35)",
            [chill_2],
        )
        con.execute(
            "INSERT INTO ab VALUES (?::UUID, 0.9, 0.05, 0.85, 0.7, 0.5, 0.9, 0.1, 0.1, 0.1, 0.8)",
            [hype_1],
        )
        con.execute(
            "INSERT INTO ab VALUES (?::UUID, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5)",
            [off_graph],
        )
        con.execute(f"COPY ab TO '{ab_path}' (FORMAT parquet)")

        con.execute("CREATE TABLE edges (seed UUID, neighbor UUID, score FLOAT)")
        con.executemany(
            "INSERT INTO edges VALUES (?::UUID, ?::UUID, ?)",
            [
                (new_chill, chill_1, 0.85),
                (new_chill, chill_2, 0.75),
                (new_hype, hype_1, 0.9),
                (isolated, uid(99), 0.5),
            ],
        )
        con.execute(f"COPY edges TO '{edges_path}' (FORMAT parquet)")
        con.close()

        written = diffuse_audio(ab_path, edges_path, out_path)
        self.assertEqual(written, 6)

        vecs = load_recording_audio(out_path)
        self.assertIn(new_chill, vecs)
        self.assertIn(new_hype, vecs)
        self.assertIn(off_graph, vecs)
        self.assertNotIn(isolated, vecs)
        self.assertGreater(vecs[new_chill][6], 0.8)
        self.assertGreater(vecs[new_hype][2], 0.75)

        filter_con = duckdb.connect(":memory:")
        filter_con.execute("CREATE TEMP TABLE editorial_tracks (recording UUID)")
        filter_con.executemany("INSERT INTO editorial_tracks VALUES (?::UUID)", [(new_chill,), (off_graph,)])
        filtered = load_recording_audio(out_path, con=filter_con)
        filter_con.close()
        self.assertEqual(set(filtered), {new_chill, off_graph})

        e_chill, _ = energy_valence(vecs[new_chill])
        e_hype, _ = energy_valence(vecs[new_hype])
        self.assertLess(e_chill, 35)
        self.assertGreater(e_hype, 75)

    def test_energy_arc_sequencing_ramps_workout_and_settles_sleep(self):
        tracks = []
        audio = {}
        for i in range(12):
            rid = uid(100 + i)
            level = i / 11.0
            tracks.append({
                "recordingId": rid,
                "artistId": uid(200 + i),
                "artistName": f"Artist {i}",
                "title": f"Track {i}",
                "genres": ["Electronic"],
                "albumId": uid(300 + i),
                "albumTitle": "Album",
                "cover": None,
                "year": 2022,
                "listeners": 1000,
            })
            audio[rid] = (level, 1.0 - level, level, 0.8, 0.5, level, 1.0 - level, 0.2, 0.2, 0.5)

        ramped = sequence_tracks(tracks, key="workout", audio=audio, energy_arc="ramp", anchor_count=1)
        settled = sequence_tracks(tracks, key="sleep", audio=audio, energy_arc="settle", anchor_count=1)

        ramp_energies = [energy_valence(audio[t["recordingId"]])[0] for t in ramped]
        settle_energies = [energy_valence(audio[t["recordingId"]])[0] for t in settled]
        self.assertGreater(sum(ramp_energies[-4:]) / 4, sum(ramp_energies[:4]) / 4)
        self.assertLess(sum(settle_energies[-4:]) / 4, sum(settle_energies[:4]) / 4)

        avg_e, avg_v = playlist_energy_valence(tracks, audio)
        self.assertIsNotNone(avg_e)
        self.assertIsNotNone(avg_v)

    def test_parse_submission_falls_back_to_filename_mbid(self):
        rid = uid(42)
        payload = make_ab_json(rid, {"happy": 0.9})
        payload["metadata"]["tags"] = {}
        parsed = parse_submission(payload, f"ab/{rid}-0.json")
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed[0], rid)

    def test_ingest_sources_supports_resumable_shards_dir_and_parallel_workers(self):
        rec_a = uid(501)
        rec_b = uid(502)
        dir_a = self.dir / "src_a"
        dir_b = self.dir / "src_b"
        dir_a.mkdir()
        dir_b.mkdir()
        (dir_a / f"{rec_a}.json").write_text(json.dumps(make_ab_json(rec_a, {"happy": 0.8})))
        (dir_b / f"{rec_b}.json").write_text(json.dumps(make_ab_json(rec_b, {"sad": 0.9})))
        shards_dir = self.dir / "shards"
        out = self.dir / "ab_parallel.parquet"
        count = ingest_sources([dir_a, dir_b], out, self.dir / "tmp", shards_dir=shards_dir, workers=2)
        self.assertEqual(count, 2)
        self.assertTrue((shards_dir / "shard-000.parquet").exists())
        self.assertTrue((shards_dir / "shard-001.parquet").exists())
        count_resumed = ingest_sources([dir_a, dir_b], out, self.dir / "tmp", shards_dir=shards_dir, workers=2)
        self.assertEqual(count_resumed, 2)

    def test_publish_hints_packs_diffused_parquet_into_sqlite_snapshot(self):
        import sqlite3
        from contextlib import closing

        rec = uid(777)
        ab_path = self.dir / "ab.parquet"
        con = duckdb.connect(":memory:")
        con.execute(
            f"COPY (SELECT '{rec}' AS recording, 0.8::DOUBLE AS danceable, 0.2::DOUBLE AS acoustic, "
            "0.4::DOUBLE AS aggressive, 0.7::DOUBLE AS electronic, 0.6::DOUBLE AS happy, "
            "0.5::DOUBLE AS party, 0.3::DOUBLE AS relaxed, 0.1::DOUBLE AS sad, "
            "0.9::DOUBLE AS instrumental, 0.75::DOUBLE AS bright, 0.85::DOUBLE AS confidence) "
            f"TO '{ab_path}' (FORMAT parquet)"
        )
        con.close()
        delta = self.dir / "audio.sqlite"
        with closing(sqlite3.connect(delta)) as db:
            count = build_snapshot(ab_path, db)
            db.commit()
            rows = db.execute("SELECT recording, features FROM audio_hints").fetchall()
        self.assertEqual(count, 1)
        self.assertEqual(rows[0][0], UUID(rec).bytes)
        self.assertEqual(rows[0][1], pack_features((0.8, 0.2, 0.4, 0.7, 0.6, 0.5, 0.3, 0.1, 0.9, 0.75), 0.85))


if __name__ == "__main__":
    unittest.main()
