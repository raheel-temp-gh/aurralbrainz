import os
import subprocess
import tempfile
import unittest
from pathlib import Path


class DailyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = Path(__file__).resolve().parents[1]
        self.state = self.root / "state"
        self.state.mkdir()
        (self.state / "watermark").write_text("old\n")
        (self.state / "stats-publish-pending").touch()
        (self.root / ".origin").write_text("ORIGIN_LOCAL_DIR=local\n")
        for name, body in {
            "curl": 'echo listenbrainz-dump-1-1-1-incremental; exit "${FAIL_LIST:-0}"',
            "python": """
case "${2:-}" in
    watermark) echo next ;;
    artists|genres|fresh|pool-stats|albums) echo "$2 ${UPLOAD_LIMIT:-100000}" >> limits ;;
    sync) if [ "$(basename "$1")" = related.py ]; then
        echo attempt >> related
        exit "${RELATED_RESULT:-0}"
    fi
    if [ "$(basename "$1")" = ids.py ] && [ "${DRY_RUN:-0}" != 1 ]; then
        [ "${HOLD_IDS:-0}" = 0 ] || exit 3
        echo changed > ids
    fi ;;
    backup) cp ids saved ;;
    status) echo "$3" > status ;;
esac
echo "${2:-}" >> steps
""",
        }.items():
            path = self.root / name
            path.write_text("#!/bin/sh\nset -eu\n" + body)
            path.chmod(0o755)
        (self.root / "lb-incr").mkdir()
        (self.root / "lb-incr/listenbrainz-dump-1-1-1-incremental.done").touch()
        (self.root / "ids").write_text("old\n")
        for name, fmt in (("stats-month", "%Y-%m"), ("similar-quarter", "%Y-Q%q")):
            (self.state / name).write_bytes(subprocess.check_output(["date", "-u", "+" + fmt]))

    def daily(self, **env):
        inherited = {k: v for k, v in os.environ.items() if k not in ("UPLOAD_LIMIT", "ARTIST_UPLOAD_LIMIT")}
        return subprocess.run(
            ["sh", str(self.repo / "deploy/daily.sh")], cwd=self.root, capture_output=True, text=True,
            env={**inherited, "DATA_DIR": str(self.root), "REPO": str(self.repo), "WORK": str(self.root), "LAB": str(self.root), "DRY_RUN": "0",
                 "PATH": f"{self.root}:{os.environ['PATH']}", "PY": str(self.root / "python"), **env},
        )

    def test_preview_does_not_commit_or_publish(self):
        result = self.daily(DRY_RUN="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.state / "watermark").read_text(), "old\n")
        self.assertTrue((self.state / "stats-publish-pending").exists())
        self.assertFalse((self.root / "status").exists())
        self.assertFalse((self.root / "saved").exists())
        self.assertIn("albums", (self.root / "steps").read_text())

    def test_related_recordings_retry_until_published_once_per_month(self):
        self.assertEqual(self.daily(RELATED_RESULT="1").returncode, 0)
        self.assertFalse((self.state / "related-month").exists())
        self.assertEqual(self.daily().returncode, 0)
        self.assertEqual(self.daily().returncode, 0)
        self.assertEqual((self.root / "related").read_text().splitlines(), ["attempt", "attempt"])

    def test_backup_includes_this_runs_ids(self):
        result = self.daily()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "limits").read_text().splitlines(),
                         ["artists 750000", "genres 750000", "fresh 750000", "pool-stats 750000", "albums 750000"])
        self.assertEqual((self.root / "saved").read_text(), "changed\n")
        self.assertEqual((self.state / "watermark").read_text(), "next\n")
        self.assertEqual((self.root / "status").read_text(), "ok\n")

    def test_artist_limit_only_applies_to_artist_documents(self):
        (self.state / "stats-publish-pending").unlink()
        for env, expected in [
            ({}, "250000"),
            ({"UPLOAD_LIMIT": "80000"}, "80000"),
            ({"UPLOAD_LIMIT": "80000", "ARTIST_UPLOAD_LIMIT": "160000"}, "160000"),
        ]:
            with self.subTest(**env):
                result = self.daily(**env)
                self.assertEqual(result.returncode, 0, result.stderr)
                other = env.get("UPLOAD_LIMIT", "100000")
                self.assertEqual((self.root / "limits").read_text().splitlines()[-5:], [
                    f"artists {expected}", f"genres {other}", f"fresh {other}", f"pool-stats {other}", f"albums {other}",
                ])

    def test_held_ids_keep_the_previous_checkpoint(self):
        result = self.daily(HOLD_IDS="1")
        self.assertEqual(result.returncode, 3)
        self.assertEqual((self.state / "watermark").read_text(), "old\n")
        self.assertTrue((self.state / "stats-publish-pending").exists())
        self.assertFalse((self.root / "saved").exists())
        self.assertEqual((self.root / "status").read_text(), "error\n")

    def test_failed_listenbrainz_listing_cannot_report_success(self):
        result = self.daily(FAIL_LIST="22")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.state / "watermark").read_text(), "old\n")
        self.assertEqual((self.root / "status").read_text(), "error\n")
