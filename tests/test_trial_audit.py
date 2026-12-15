import hashlib
import json
import unittest
from datetime import timedelta
from unittest.mock import patch

from tests import test_forward_intake as example
from trial_audit import inspect
from trial_schedule import job


class TrialAuditTest(unittest.TestCase):
    def setUp(self):
        f = self.f = example.IntakeTest()
        f.seed = 2
        f.setUp()
        self.addCleanup(f.doCleanups)
        calendar = f.root / "calendar.json"
        calendar.write_text(json.dumps(f.cal), encoding="utf-8")
        plan = next((f.root / "protocol").glob("*.json"))
        self.args = (f.root, hashlib.sha256(plan.read_bytes()).hexdigest(),
                     hashlib.sha256(calendar.read_bytes()).hexdigest())
        self.first = f.at(85).replace(minute=30)
        self.retry = self.first.replace(hour=20)

    def audit(self, now):
        root = self.f.root

        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}

        before = snapshot()
        with patch("trial_feed.fetch") as contact, patch("swing.forward.compare") as score:
            result = inspect(*self.args, now)
            contact.assert_not_called()
            score.assert_not_called()
        self.assertEqual(snapshot(), before)
        return result

    def collect(self, now, end=85):
        def fetch(codes, day, output):
            self.f.write(output, self.f.rows(84, end))
        with patch("trial_feed.fetch", side_effect=fetch):
            job(*self.args, now, False)

    def test_absent_before_and_after_deadlines(self):
        self.assertEqual(self.audit(self.f.start)["status"], "before_start")
        self.assertEqual(self.audit(self.first)["status"], "waiting")
        self.assertEqual(self.audit(self.first + timedelta(minutes=15))["status"], "retry_pending")
        status = self.audit(self.retry + timedelta(minutes=15))
        self.assertEqual((status["status"], status["attempt"]), ("missing", "absent"))
        self.assertIsNone(status["candidates"])
        self.assertEqual(self.audit(self.f.at(86))["status"], "missing")

    def test_interruption_and_invalid_log(self):
        folder = self.f.root / "logs"
        folder.mkdir()
        path = folder / self.first.strftime("%Y-%m-%d_%H%M%S_%f.json")
        path.write_text(json.dumps(dict(started=self.first.isoformat(), completed=False)), encoding="utf-8")
        self.assertEqual(self.audit(self.first)["attempt"], "running")
        self.assertEqual(self.audit(self.retry)["attempt"], "stalled")
        path.write_text("{", encoding="utf-8")
        self.assertEqual(self.audit(self.retry)["status"], "invalid")

    def test_failed_acquisition_retry_and_backfill(self):
        with patch("trial_feed.fetch", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                job(*self.args, self.first, False)
        result = self.audit(self.first + timedelta(minutes=20))
        self.assertEqual((result["status"], result["attempt"]), ("retry_pending", "failed"))
        self.collect(self.retry)
        result = self.audit(self.retry)
        self.assertEqual(result["status"], "no_candidates")
        self.assertEqual(result["candidates"], 0)
        self.assertEqual(result["saved"], 1)
        late = self.f.at(87).replace(hour=21)
        self.assertEqual(self.audit(late)["missing"], self.f.days[86:88])
        self.collect(late, 87)
        self.assertEqual(self.audit(late)["saved"], 3)
        self.assertEqual(self.audit(late)["missing"], [])

    def test_candidates_require_complete_evidence(self):
        now = self.f.at(117).replace(minute=30)
        self.collect(now, 117)
        result = self.audit(now)
        self.assertEqual((result["status"], result["candidates"]), ("ready", 1))
        log = next((self.f.root / "logs").glob("*.json"))
        data = json.loads(log.read_text(encoding="utf-8"))
        data["result"]["saved"] += 1
        log.write_text(json.dumps(data), encoding="utf-8")
        result = self.audit(now)
        self.assertEqual(result["status"], "unconfirmed")
        self.assertIsNone(result["candidates"])

    def test_running_retry_does_not_raise_an_alarm_or_expose_candidates(self):
        self.collect(self.first)
        path = self.f.root / "logs" / self.retry.strftime("%Y-%m-%d_%H%M%S_%f.json")
        path.write_text(json.dumps(dict(started=self.retry.isoformat(), completed=False)), encoding="utf-8")
        result = self.audit(self.retry)
        self.assertEqual(result["status"], "checking")
        self.assertIsNone(result["candidates"])
        self.assertEqual(self.audit(self.retry + timedelta(minutes=15))["status"], "unconfirmed")

    def test_detect_changed_session_and_configuration(self):
        self.collect(self.first)
        path = next((self.f.root / "sessions").glob("*.json"))
        contents = path.read_bytes()
        path.unlink()
        self.assertEqual(self.audit(self.first)["status"], "invalid")
        data = json.loads(contents)
        data["trial"] = "other"
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.audit(self.first)
        path.write_bytes(contents)
        with self.assertRaises(ValueError):
            inspect(self.f.root, self.args[1], "wrong", self.first)
        (self.f.root / "swing").mkdir()
        with self.assertRaises(ValueError):
            self.audit(self.first)

    def test_never_scores_on_final_day(self):
        now = self.f.end.replace(minute=30)
        with patch("swing.forward.compare", return_value="test report"):
            self.collect(now, 144)
        self.assertTrue(self.audit(now)["scored"])
        path = next((self.f.root / "scores").glob("*.json"))
        bad = json.loads(path.read_text(encoding="utf-8"))
        bad["protocol"] = "other"
        path.write_text(json.dumps(bad), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.audit(now)
        path.unlink()
        self.assertEqual(self.audit(now)["status"], "unscored")
        self.assertFalse(path.exists())
