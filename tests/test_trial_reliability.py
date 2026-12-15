import json
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from tests import test_trial_audit as fixture
from trial_reliability import main, summarize
from trial_schedule import job


class ReliabilityTest(unittest.TestCase):
    def setUp(self):
        self.audit = fixture.TrialAuditTest()
        self.audit.setUp()
        self.addCleanup(self.audit.doCleanups)
        self.root, self.plan, self.calendar = self.audit.args

    def summary(self, now):
        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.rglob("*") if p.is_file()}

        before = snapshot()
        with patch("trial_feed.fetch") as fetch, patch("swing.forward.compare") as score:
            report = summarize(*self.audit.args, now)
            fetch.assert_not_called()
            score.assert_not_called()
        self.assertEqual(before, snapshot())
        return report

    def test_retry_then_later_backfill_does_not_erase_missed_day(self):
        audit = self.audit
        with patch("trial_feed.fetch", side_effect=OSError("private message")):
            with self.assertRaises(OSError):
                job(*audit.args, audit.first, False)
        self.assertEqual(self.summary(audit.first)["counts"], {"pending": 1})
        audit.collect(audit.retry)
        audit.collect(audit.f.at(87).replace(minute=30), 87)
        report = self.summary(audit.f.at(87).replace(hour=21))
        self.assertEqual(report["counts"], {"retry_success": 1, "unconfirmed": 1, "first_success": 1})
        self.assertEqual(report["saved"], 3)
        self.assertEqual(report["days"][1]["attempt"], "absent")
        self.assertNotIn("private message", json.dumps(report))

    def test_current_day_and_missing_deadline(self):
        audit = self.audit
        self.assertEqual(self.summary(audit.f.start)["days"], [])
        self.assertEqual(self.summary(audit.first)["counts"], {"pending": 1})
        self.assertEqual(self.summary(audit.retry + timedelta(minutes=15))["counts"], {"missing": 1})
        audit.collect(audit.retry)
        self.assertEqual(self.summary(audit.retry)["counts"], {"late_success": 1})

    def test_all_sessions_have_first_attempt_evidence(self):
        audit = self.audit
        with patch("swing.forward.compare", return_value="fixture report"):
            for i in range(85, 145):
                audit.collect(audit.f.at(i).replace(minute=30), i)
        report = self.summary(audit.f.end.replace(hour=21))
        self.assertEqual(report["counts"], {"first_success": 60})
        self.assertEqual(report["status"], "ok")

    def test_corrupt_earlier_attempt_is_not_a_recovery(self):
        audit = self.audit
        audit.collect(audit.first)
        audit.collect(audit.retry)
        self.assertEqual(self.summary(audit.retry)["counts"], {"first_success": 1})
        first = min((self.root / "logs").glob("*.json"))
        first.write_text("{", encoding="utf-8")
        self.assertEqual(self.summary(audit.retry)["counts"], {"invalid": 1})

    def test_later_failure_and_missing_session(self):
        audit = self.audit
        audit.collect(audit.first)
        with patch("trial_schedule.feed", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                job(*audit.args, audit.retry, False)
        self.assertEqual(self.summary(audit.retry)["counts"], {"unconfirmed": 1})
        next((self.root / "sessions").glob("*.json")).unlink()
        self.assertEqual(self.summary(audit.retry)["counts"], {"invalid": 1})

    def test_final_day_requires_score_and_never_recalculates(self):
        audit = self.audit
        with patch("swing.forward.compare", return_value="fixture report"):
            audit.collect(audit.f.end, 144)
        result = self.summary(audit.f.end)
        self.assertEqual(result["counts"], {"unconfirmed": 59, "first_success": 1})
        self.assertEqual(result["status"], "review")
        next((self.root / "scores").glob("*.json")).unlink()
        self.assertEqual(self.summary(audit.f.end)["days"][-1]["status"], "invalid")

    def test_cli_and_tampering(self):
        args = ["--root", str(self.root), "--plan-sha", self.plan, "--calendar-sha", self.calendar]
        with patch("trial_reliability.datetime") as clock, redirect_stdout(StringIO()) as output:
            clock.now.return_value = self.audit.retry + timedelta(minutes=16)
            self.assertEqual(main(args), 1)
        self.assertEqual(json.loads(output.getvalue())["counts"], {"missing": 1})
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(main(args[:-1] + ["wrong"]), 1)
        self.assertEqual(json.loads(output.getvalue()), {"status": "invalid"})
