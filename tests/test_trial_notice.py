import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import timedelta, timezone
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from tests import test_trial_audit as fixture
from trial_notice import main
from trial_schedule import job


class NoticeTest(unittest.TestCase):
    def setUp(self):
        self.audit = fixture.TrialAuditTest()
        self.audit.setUp()
        self.addCleanup(self.audit.doCleanups)
        root, plan, cal = self.audit.args
        self.args = ["--root", str(root), "--plan-sha", plan, "--calendar-sha", cal]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        if os.name == "nt":
            sound = patch("winsound.MessageBeep")
            sound.start()
            self.addCleanup(sound.stop)

    def run_at(self, when, show=True, error=None, directory=None):
        root = self.audit.f.root

        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}

        before = snapshot()
        args = self.args + (["--show", str(directory or self.out)] if show else [])
        with patch("trial_notice.datetime") as clock, patch("trial_notice.popup", side_effect=error,
                return_value="timeout") as popup, redirect_stdout(StringIO()) as output:
            clock.now.return_value = when
            code = main(args)
        self.assertEqual(snapshot(), before)
        result = json.loads(output.getvalue())
        self.assertEqual(popup.call_count, int(error is not None or result["display"] == "timeout"))
        self.assertNotIn("private", output.getvalue())
        self.assertNotIn(str(root), output.getvalue())
        return code, result["reason"], result["display"]

    def test_deadline_once_and_recovery(self):
        audit = self.audit
        when = audit.retry + timedelta(minutes=15)
        for early in (audit.f.start, audit.first, when - timedelta(seconds=1)):
            self.assertEqual(self.run_at(early), (0, None, "off"))
        self.assertEqual(self.run_at(when, False), (1, "absent", "off"))
        self.assertFalse(list(self.out.iterdir()))
        self.assertEqual(self.run_at(when), (1, "absent", "timeout"))
        self.assertEqual(self.run_at(when), (1, "absent", "suppressed"))
        audit.collect(when)
        self.assertEqual(self.run_at(when), (0, None, "off"))

    def test_earlier_gap_is_not_a_new_evening_alarm(self):
        audit = self.audit
        following = audit.f.at(86)
        self.assertEqual(self.run_at(following), (0, None, "off"))
        audit.collect(following, 86)
        self.assertEqual(self.run_at(following.replace(hour=22)), (0, None, "off"))

    def test_failed_attempt_can_be_notified_immediately_and_retried(self):
        audit = self.audit
        with patch("trial_feed.fetch", side_effect=OSError("private")):
            with self.assertRaises(OSError):
                job(*audit.args, audit.retry, False)
        now = audit.retry + timedelta(seconds=3)
        self.assertEqual(self.run_at(now, error=subprocess.TimeoutExpired("private", 30)),
                         (2, "failed", "error"))
        self.assertEqual(self.run_at(now), (1, "failed", "timeout"))
        self.assertEqual(self.run_at(now), (1, "failed", "suppressed"))
        log = next((audit.f.root / "logs").glob("*.json"))
        log.write_text("{", encoding="utf-8")
        self.assertEqual(self.run_at(now), (1, "review", "timeout"))

    def test_running_waits_and_invalid_history_location_cannot_write(self):
        audit = self.audit
        folder = audit.f.root / "logs"
        folder.mkdir()
        path = folder / audit.retry.strftime("%Y-%m-%d_%H%M%S_%f.json")
        started = audit.retry.astimezone(timezone.utc).isoformat()
        path.write_text(json.dumps(dict(started=started, completed=False)), encoding="utf-8")
        self.assertEqual(self.run_at(audit.retry), (0, None, "off"))
        now = audit.retry + timedelta(minutes=15)
        self.assertEqual(self.run_at(now, directory=audit.f.root), (2, "stalled", "error"))
        self.assertEqual(self.run_at(now), (1, "stalled", "timeout"))

    def test_after_trial_only_warn_once(self):
        end = self.audit.f.end
        self.assertEqual(self.run_at(end + timedelta(days=1)), (1, "ended", "timeout"))
        self.assertEqual(self.run_at(end + timedelta(days=2)), (1, "ended", "suppressed"))
