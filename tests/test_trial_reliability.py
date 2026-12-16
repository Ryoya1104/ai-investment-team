import json
import os
import unittest
from contextlib import redirect_stdout
from datetime import timedelta, timezone
from io import StringIO
from unittest.mock import Mock, patch

from tests import test_trial_audit as fixture
from trial_reliability import main, summarize
from trial_reconnect import resume_once
from trial_schedule import job


class ReliabilityTest(unittest.TestCase):
    def setUp(self):
        if os.name == "nt":
            beep = patch("winsound.MessageBeep")
            beep.start()
            self.addCleanup(beep.stop)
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

    def test_recovery_after_work_and_late_same_day_success(self):
        audit = self.audit
        current, following = audit.f.days[85:87]
        before = self.summary(audit.first.replace(hour=15, minute=59))["recovery"]
        self.assertEqual(before, dict(state="waiting", missing=[current],
                                      next_slot_jst=current + "T16:30+09:00"))
        with patch("trial_feed.fetch", side_effect=OSError("offline")):
            for when in (audit.first, audit.retry):
                with self.assertRaises(OSError):
                    job(*audit.args, when, False)
        now = audit.retry.replace(hour=22, minute=15)
        self.assertEqual(self.summary(now.astimezone(timezone.utc))["recovery"],
                         dict(state="available", missing=[current],
                              next_slot_jst=following + "T16:30+09:00"))
        audit.collect(now)
        report = self.summary(now)
        self.assertEqual(report["counts"], {"retry_success": 1})
        self.assertEqual(report["recovery"], dict(state="not_needed", missing=[], next_slot_jst=None))

    def test_missing_first_slot_and_failed_evening_are_visible_after_recovery(self):
        audit = self.audit
        before = self.summary(audit.retry)["days"][0]
        self.assertEqual(before["slots"], {"16:30": ["absent"], "20:30": ["pending"], "other": []})
        with patch("trial_feed.fetch", side_effect=OSError("private failure")):
            with self.assertRaises(OSError):
                job(*audit.args, audit.retry, False)
        now = audit.retry + timedelta(seconds=5)
        report = self.summary(now)
        self.assertEqual((report["status"], report["latest"]), ("review", "missing"))
        self.assertEqual(report["counts"], {"missing": 1})
        self.assertEqual(report["recovery"]["state"], "available")
        self.assertNotIn("private failure", json.dumps(report))
        self.assertEqual(report["days"][0]["slots"],
                         {"16:30": ["absent"], "20:30": ["failed"], "other": []})
        later = now.replace(hour=22)
        audit.collect(later)
        recovered = self.summary(later)
        self.assertEqual(recovered["counts"], {"retry_success": 1})
        self.assertEqual(recovered["days"][0]["slots"],
                         {"16:30": ["absent"], "20:30": ["failed"], "other": ["complete"]})

    def test_failed_before_evening_slot_does_not_cancel_it(self):
        audit = self.audit
        early = audit.retry - timedelta(seconds=1)
        with patch("trial_feed.fetch", side_effect=OSError("offline")):
            for when in (audit.first, early):
                with self.assertRaises(OSError):
                    job(*audit.args, when, False)
                self.assertEqual(self.summary(when)["latest"], "retry_pending")
        self.assertEqual(self.summary(audit.retry)["counts"], {"pending": 1})
        self.assertEqual(self.summary(audit.retry + timedelta(minutes=15))["latest"], "missing")
        next_day = audit.f.at(86)
        audit.collect(next_day, 86)
        first = self.summary(next_day)["days"][0]
        self.assertEqual(first["status"], "unconfirmed")
        self.assertEqual(first["slots"], {"16:30": ["failed"], "20:30": ["absent"], "other": ["failed"]})

    def test_interactive_recovery_across_actual_evening_log(self):
        audit = self.audit
        now = audit.retry - timedelta(minutes=1)

        def screen(wait, *, launch):
            nonlocal now
            if launch:
                with patch("trial_feed.fetch", side_effect=OSError("offline")):
                    with self.assertRaises(OSError):
                        job(*audit.args, audit.retry, False)
                now = audit.retry + timedelta(seconds=15)
            return "main"

        def acquire(day):
            self.assertEqual(day, audit.retry.date().isoformat())
            audit.collect(now)
            return True

        request = Mock(side_effect=acquire)
        for expected in ("requested", "skip"):
            result = resume_once(lambda: self.summary(now), lambda: True, request, screen=screen,
                                 clock=lambda: now)
            self.assertEqual(result, expected)
        request.assert_called_once()
        day = self.summary(now)["days"][0]
        self.assertEqual(day["status"], "retry_success")
        self.assertEqual(day["slots"]["20:30"], ["failed", "complete"])

    def test_evening_records_keep_order_and_running_attempt_grace_period(self):
        audit = self.audit
        with patch("trial_feed.fetch", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                job(*audit.args, audit.retry, False)
        late = audit.retry + timedelta(minutes=14)
        path = self.root / "logs" / late.strftime("%Y-%m-%d_%H%M%S_%f.json")
        path.write_text(json.dumps(dict(started=late.isoformat(), completed=False)), encoding="utf-8")
        report = self.summary(late + timedelta(minutes=1))
        self.assertEqual((report["latest"], report["recovery"]["state"]), ("checking", "running"))
        self.assertEqual(report["days"][0]["slots"]["20:30"], ["failed", "running"])
        stalled = self.summary(late + timedelta(minutes=15))
        self.assertEqual(stalled["latest"], "missing")
        self.assertEqual(stalled["days"][0]["slots"]["20:30"], ["failed", "stalled"])

    def test_recovery_skips_weekend_and_waits_for_the_next_close(self):
        f = self.audit.f
        i = next(i for i in range(85, 100) if f.at(i).weekday() == 4)
        friday = f.at(i)
        at_close = self.summary(friday)["recovery"]
        self.assertEqual(at_close["state"], "available")
        self.assertEqual(at_close["next_slot_jst"], f.days[i] + "T16:30+09:00")
        after_first = self.summary(friday.replace(hour=17))["recovery"]
        self.assertEqual(after_first["next_slot_jst"], f.days[i] + "T20:30+09:00")
        for when in (friday + timedelta(days=1), f.at(i + 1).replace(hour=8)):
            result = self.summary(when)["recovery"]
            self.assertEqual(result, dict(state="waiting", missing=f.days[85:i + 1],
                                          next_slot_jst=f.days[i + 1] + "T16:30+09:00"))

    def test_recovery_backfill_keeps_the_day_that_failed_twice(self):
        audit = self.audit
        with patch("trial_feed.fetch", side_effect=OSError("offline")):
            for when in (audit.first, audit.retry):
                with self.assertRaises(OSError):
                    job(*audit.args, when, False)
        following = audit.f.at(86).replace(minute=30)
        self.assertEqual(self.summary(following)["recovery"]["missing"], audit.f.days[85:87])
        audit.collect(following, 86)
        report = self.summary(following)
        self.assertEqual(report["counts"], {"unconfirmed": 1, "first_success": 1})
        self.assertEqual(report["recovery"]["state"], "not_needed")
        self.assertEqual(report["status"], "review")

    def test_recovery_running_invalid_and_last_possible_day(self):
        audit = self.audit
        end = audit.f.end.replace(hour=23, minute=58)
        report = self.summary(end)["recovery"]
        self.assertEqual(report["state"], "available")
        self.assertIsNone(report["next_slot_jst"])
        self.assertEqual(self.summary(end + timedelta(minutes=1))["recovery"]["state"], "ended")
        self.assertEqual(self.summary(end + timedelta(days=1))["recovery"]["state"], "ended")
        folder = self.root / "logs"
        folder.mkdir()
        log = folder / end.strftime("%Y-%m-%d_%H%M%S_%f.json")
        log.write_text(json.dumps(dict(started=end.isoformat(), completed=False)), encoding="utf-8")
        self.assertEqual(self.summary(end)["recovery"]["state"], "running")
        log.write_text("{", encoding="utf-8")
        self.assertEqual(self.summary(end)["recovery"]["state"], "review")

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
        self.assertIsNone(self.summary(audit.retry)["days"][0]["slots"])
        self.assertEqual(self.summary(audit.f.at(86))["recovery"]["state"], "review")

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
