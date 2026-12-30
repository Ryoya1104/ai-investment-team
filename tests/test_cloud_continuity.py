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

    def test_daily_includes_unlisted_day_and_same_day_retries(self):
        from datetime import timedelta
        sample = audit.start(self.root)
        sha = sample["sha"]
        start = (audit.local(sample["created"]) + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)

        def at(day, minute):
            return start + timedelta(days=day, minutes=minute)

        def probe(day, minute):
            audit.probe(self.root, sha, iter([at(day, minute), at(day, minute+1)]).__next__)

        probe(0, 1)
        probe(0, 2)
        probe(1, -1)
        probe(1, 9)
        with patch.object(audit, "check", side_effect=ValueError):
            probe(2, 1)
        probe(2, 3)
        with patch.object(audit, "history", wraps=audit.history) as history:
            result = audit.daily(self.root, sha, start, at(2, 10), at(3, 0))
        history.assert_called_once()
        self.assertEqual(result["status"], "unconfirmed")
        self.assertEqual(result["verified_days"], 2)
        self.assertEqual(result["expected_days"], 3)
        self.assertEqual(result["windows"][1]["incomplete"], 1)
        self.assertEqual(result["windows"][2]["failed"], 1)
        self.assertEqual(result["repeated_days"], 2)
        self.assertEqual(result["outside_attempts"], 1)
        self.assertEqual(result["missing_days"], [])
        self.assertEqual(result["unconfirmed_days"], [at(1, 0).date().isoformat()])
        missed = audit.daily(self.root, sha, start, at(3, 10), at(4, 0))
        self.assertEqual(missed["missing_days"], [at(3, 0).date().isoformat()])
        for until in (start, at(2, 0), at(3, 1)):
            with self.assertRaises(ValueError):
                audit.daily(self.root, sha, start, until, at(3, 0))

    def test_daily_distinguishes_success_then_failure_from_retry_and_late_finish(self):
        from datetime import timedelta
        sample = audit.start(self.root)
        sha = sample["sha"]
        start = (audit.local(sample["created"]) + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)

        def at(minutes):
            return start + timedelta(minutes=minutes)

        def probe(left, right):
            audit.probe(self.root, sha, iter([at(left), at(right)]).__next__)

        probe(10, 11)
        probe(9, 10)
        with patch.object(audit, "check", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            probe(8, 9)
        with patch.object(audit, "check", side_effect=ValueError):
            probe(4, 5)
        probe(0, 2)
        probe(-1, 1)
        report = audit.daily(self.root, sha, start, at(10), at(12))
        row, = report["windows"]
        self.assertEqual((row["status"], row["incomplete"]), ("verified", 2))
        self.assertEqual(row["outside_starts"], [at(-1).isoformat(), at(10).isoformat()])
        self.assertEqual([item["status"] for item in row["timeline"]],
                         ["verified", "failed", "unfinished", "late"])
        self.assertIsNone(row["timeline"][2]["finished"])
        self.assertEqual(row["timeline"][3]["finished"], at(10).isoformat())
        self.assertEqual(report["mixed_days"], [start.date().isoformat()])
