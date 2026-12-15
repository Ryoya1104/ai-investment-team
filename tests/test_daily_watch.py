import json
import tempfile
import unittest
from datetime import datetime, time, timezone
from pathlib import Path
from unittest.mock import Mock

from swing.daily_watch import inspect, notify
from swing.local_day import JST


class WatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = datetime(2026, 12, 15, 19, tzinfo=JST)
        self.day = self.now.date().isoformat()
        self.calendar = self.root / "calendar.json"
        self.sessions("1")
        self.status = self.root / "status" / f"{self.day}.json"
        self.status.parent.mkdir()
        self.result = self.root / "research" / self.status.name
        self.result.parent.mkdir()

    def sessions(self, *flags):
        self.calendar.write_text(json.dumps([{"Date": self.day, "HolDiv": v} for v in flags]))

    def check(self):
        return inspect(self.root, self.calendar, self.now.astimezone(timezone.utc), time(18))

    def mark(self, state, n=0):
        self.status.write_text(json.dumps(dict(date=self.day, state=state, updated=self.now.isoformat(),
                                               candidates=n, tasks=0, usable=10, expected=10)))

    def test_calendar_and_deadline(self):
        self.assertEqual(self.check(), "absent")
        for flags in ([], ["1", "1"], ["x"]):
            self.sessions(*flags)
            self.assertEqual(self.check(), "calendar")
        for flag in [0, "3"]:
            self.sessions(flag)
            self.assertEqual(self.check(), "closed")
        self.calendar.unlink()
        self.assertEqual(self.check(), "calendar")
        self.now = self.now.replace(hour=17)
        self.assertEqual(self.check(), "early")

    def test_unfinished_and_invalid(self):
        for state in ("waiting", "checking", "missing", "blocked"):
            self.mark(state)
            self.assertEqual(self.check(), state if state in ("missing", "blocked") else "stalled")
        self.status.write_text("{")
        self.assertEqual(self.check(), "invalid")
        self.mark("no_candidates")
        self.assertEqual(self.check(), "invalid")
        self.result.write_text(json.dumps(dict(date=self.day, stage="research_only", usable=10,
                                               expected=10, tasks=[], record=dict(date=self.day, candidates=[]))))
        self.assertEqual(self.check(), "no_candidates")
        self.mark("ready", 1)
        self.assertEqual(self.check(), "invalid")
        self.result.write_text("null")
        self.assertEqual(self.check(), "invalid")

    def test_notify_only_on_change_and_recovery(self):
        play = Mock()
        for state in ("early", "closed", "ready", "no_candidates"):
            notify(self.root, self.day, state, play)
        play.assert_not_called()
        for state in ("missing", "missing", "blocked", "ready", "blocked"):
            notify(self.root, self.day, state, play)
        self.assertEqual(play.call_count, 3)
        with self.assertRaises(RuntimeError):
            notify(self.root, self.day, "absent", Mock(side_effect=RuntimeError))
        notify(self.root, self.day, "absent", play)
        self.assertEqual(play.call_count, 4)
