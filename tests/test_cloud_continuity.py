import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import cloud_continuity as audit


class ContinuityTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "synthetic"

    def test_fresh_process_can_read_without_recreating(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError), \
                patch("subprocess.run", side_effect=AssertionError):
            created = audit.start(self.root)
        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns)
                    for p in self.root.rglob("*") if p.is_file()}
        before = snapshot()
        with patch("cloud_preview.prepare", side_effect=AssertionError), \
                patch("light_schedule.job", side_effect=AssertionError), \
                patch("subprocess.run", side_effect=AssertionError), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(audit.main(["check", "--root", str(self.root), "--sha", created["sha"]]), 0)
        replay = json.loads(out.getvalue())
        self.assertEqual(replay, dict(created, status="verified"))
        self.assertEqual((replay["companies"], replay["roles"]), (2, 3))
        self.assertEqual(before, snapshot())
        self.assertFalse((self.root / "fixture" / "journal").exists())
        with self.assertRaises(FileExistsError):
            audit.start(self.root)

    def test_missing_directory_and_wrong_receipt_never_initialize(self):
        with self.assertRaises(OSError):
            audit.check(self.root, "0"*64)
        self.assertFalse(self.root.exists())
        first = audit.start(self.root)
        second = audit.start(self.root.parent / "another")
        self.assertNotEqual(first["sha"], second["sha"])
        with self.assertRaises(ValueError):
            audit.check(self.root, second["sha"])

    def test_changes_in_material_answer_or_report_block_replay(self):
        saved = audit.start(self.root)
        for group in ("bars", "inputs", "responses"):
            file = next((self.root / "fixture" / group).rglob("*.json"))
            body = file.read_bytes()
            file.unlink()
            with self.assertRaises(ValueError):
                audit.check(self.root, saved["sha"])
            self.assertFalse(file.exists())
            file.write_bytes(body + b" ")
            with self.assertRaises(ValueError):
                audit.check(self.root, saved["sha"])
            file.write_bytes(body)
        with patch("cloud_preview.review", return_value="changed"), self.assertRaises(ValueError):
            audit.check(self.root, saved["sha"])
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(audit.main(["check", "--root", str(self.root), "--sha", "invalid"]), 1)
        self.assertNotIn(str(self.root), out.getvalue())

    def test_closed_window_includes_failure_and_incomplete_then_success(self):
        from datetime import timedelta
        sample = audit.start(self.root)
        sha = sample["sha"]
        start = audit.local(sample["created"])
        tick = lambda n: start + timedelta(minutes=n)
        def probe(left, right):
            return audit.probe(self.root, sha, iter([tick(left), tick(right)]).__next__)
        def window(a, b):
            return audit.audit(self.root, sha, tick(a), tick(b), tick(10))

        with patch.object(audit, "check", side_effect=ValueError):
            self.assertEqual(probe(1, 2)["status"], "failed")
        with patch.object(audit, "check", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            probe(2, 3)
        self.assertEqual(window(0, 1)["status"], "missing")
        self.assertEqual(window(1, 3)["status"], "unconfirmed")
        with patch("cloud_preview.prepare", side_effect=AssertionError):
            probe(3, 4)
        self.assertEqual(window(1, 4)["incomplete"], 2)
        self.assertEqual(window(1, 5), dict(status="verified", attempts=3, incomplete=1,
                                           verified=1, failed=1, first_start=tick(1).isoformat(),
                                           first_verified=tick(4).isoformat()))
        with self.assertRaises(ValueError):
            window(1, 11)
        end = next((self.root/"attempts").glob("*/end.json"))
        data = json.loads(end.read_text())
        data["sha"] = "other"
        end.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            window(0, 10)

    def test_each_expected_window_needs_its_own_completed_read(self):
        from datetime import timedelta
        sample = audit.start(self.root)
        sha = sample["sha"]
        origin = audit.local(sample["created"])
        def tick(minutes):
            return origin + timedelta(minutes=minutes)
        def match(*windows):
            return audit.match(self.root, sha, windows, tick(1500))

        audit.probe(self.root, sha, iter([tick(1), tick(2)]).__next__)
        audit.probe(self.root, sha, iter([tick(3), tick(4)]).__next__)
        yesterday, today = (tick(-1), tick(5)), (tick(1440), tick(1450))
        data = match(yesterday, today)
        self.assertEqual(data["status"], "unconfirmed")
        self.assertEqual([r["status"] for r in data["windows"]], ["verified", "missing"])
        audit.probe(self.root, sha, iter([tick(1441), tick(1450)]).__next__)
        self.assertEqual(match(yesterday, today)["windows"][1]["incomplete"], 1)
        audit.probe(self.root, sha, iter([tick(1443), tick(1444)]).__next__)
        data = match(yesterday, today)
        self.assertEqual(data["status"], "verified")
        self.assertEqual(data["verified_days"], 2)
        self.assertEqual(match((tick(1), tick(3)), (tick(3), tick(5)))["verified_days"], 1)
        for invalid in ((), (today, yesterday), (yesterday, yesterday),
                        (yesterday, (tick(4), tick(8))), ((tick(2), tick(1501)),)):
            with self.assertRaises(ValueError):
                match(*invalid)
