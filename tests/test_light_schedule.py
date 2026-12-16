import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import light_day
import light_schedule as schedule
import light_windows as connection


class Demo(light_day.Demo):
    def __init__(self):
        super().__init__()
        self.calls = 0
        self.empty = False
        self.outage = None

    def _get(self, path, params):
        self.calls += 1
        if self.outage == path:
            raise OSError("must-not-be-logged")
        if path == "/markets/calendar":
            start = datetime.fromisoformat(params["from"])
            end = datetime.fromisoformat(params["to"])
            days = (start + timedelta(days=i) for i in range((end - start).days + 1))
            return [dict(Date=d.date().isoformat(), HolDiv=int(d.weekday() < 5)) for d in days]
        if path == "/fins/summary":
            return [] if self.empty else [dict(DiscDate=params["date"], DiscTime="15:00:00",
                                               DiscNo="1", Code="10000")]
        return super()._get(path, params)


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.api = Demo()
        self.start = self.api.now.date()

    def simulate(self, moment):
        return schedule.run(self.api, self.root, self.start, clock=lambda: moment, min_stocks=30)

    def test_before_after_and_night(self):
        at = self.api.now
        self.assertEqual(self.simulate(at.replace(hour=16, minute=44)), [])
        self.assertEqual(self.api.calls, 0)
        first = self.simulate(at.replace(hour=16, minute=45))
        self.assertEqual([e["status"] for e in first], ["pending", "received", "checked"])
        self.assertFalse(first[1]["later_day"])
        self.assertEqual(self.api.calls, 152 + 149)
        evening = self.simulate(at.replace(hour=18, minute=15))
        self.assertEqual([e["status"] for e in evening], ["received", "saved", "checked"])
        self.assertEqual(evening[0]["slot"], "evening")
        night = at + timedelta(hours=7, minutes=45)
        self.api.empty = True
        self.assertEqual(self.simulate(night)[0]["status"], "empty")
        self.api.empty = False
        retry = self.simulate(night + timedelta(hours=6))
        self.assertEqual((retry[0]["slot"], retry[0]["later_day"]), ("overnight", True))
        calls = self.api.calls
        self.assertEqual([e["status"] for e in self.simulate(night + timedelta(hours=7))],
                         ["saved", "saved", "checked"])
        self.assertEqual(self.api.calls, calls + 1)

    def test_record_expected_dates_even_after_failed_data_requests(self):
        self.api.outage = "/equities/master"
        days = []
        events = schedule.run(self.api, self.root, self.start, clock=lambda: self.api.now,
                              min_stocks=30, target_days=days)
        self.assertEqual(days, [self.start.isoformat()])
        self.assertEqual(events[1]["status"], "error")

    def test_late_run_real_clock_and_independent_failures(self):
        morning = self.api.now + timedelta(hours=15)
        self.api.outage = "/fins/summary"
        events = self.simulate(morning)
        self.assertEqual([e["status"] for e in events], ["error", "received", "checked"])
        self.assertTrue(events[1]["later_day"])
        self.assertEqual(events[1]["date"], self.start.isoformat())
        self.assertFalse((self.root / "research" / (morning.date().isoformat() + ".json")).exists())
        self.api.outage = None
        self.assertEqual([e["status"] for e in self.simulate(morning)], ["received", "saved", "checked"])
        with self.assertRaises(ValueError):
            light_day.collect(self.api, self.root, clock=lambda: morning,
                              target_date=morning.date() + timedelta(days=1))

    def test_saved_record_mismatch_and_calendar_gap(self):
        at = self.api.now
        self.simulate(at)
        next((self.root / "coverage").glob("*.json")).write_text("{}", encoding="utf8")
        self.assertEqual(self.simulate(at)[1]["status"], "error")
        with patch.object(self.api, "_get", return_value=[]):
            with self.assertRaises(ValueError):
                self.simulate(at)

    def test_no_error_text_in_job_logs(self):
        (self.root / "start-date.txt").write_text(self.start.isoformat(), encoding="ascii")
        self.api.outage = "/markets/calendar"
        report = schedule.job(self.root, factory=lambda: self.api, clock=lambda: self.api.now)
        self.assertEqual((report["status"], report["calls"]), ("error", 1))
        files = list((self.root / "runs").rglob("*.json"))
        self.assertEqual(len(files), 2)
        for path in files:
            self.assertNotIn("must-not-be-logged", path.read_text(encoding="utf-8"))

    def test_coverage_stop_does_not_repeatedly_download_or_publish(self):
        at = self.api.now
        get = self.api._get
        days = list(self.api.dates)[:4]

        def missing(path, params):
            rows = get(path, params)
            if path.endswith("/daily") and params["date"] in days:
                rows[days.index(params["date"])].update(dict.fromkeys(light_day.FIELDS))
            return rows

        with patch.object(self.api, "_get", side_effect=missing):
            events = self.simulate(at)
            self.assertEqual(events[1]["status"], "history_shortfall")
            self.assertEqual(events[2]["status"], "checked")
            self.assertIn("study", events[2])
            self.assertTrue((self.root / "study" / f"{self.start}.json").exists())
        calls = self.api.calls
        self.assertEqual(self.simulate(at)[1]["status"], "history_shortfall")
        self.assertEqual(self.api.calls, calls + 1)
        self.assertFalse((self.root / "research").exists())

    def test_no_persist_on_invalid_access(self):
        with patch.object(connection, "root_dir", return_value=self.root), \
                patch.object(connection, "check_access", side_effect=ValueError):
            with self.assertRaises(ValueError):
                connection.configure("test-only")
        self.assertFalse(list(self.root.iterdir()))

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_windows_protected_roundtrip_no_replacement(self):
        with patch.object(connection, "root_dir", return_value=self.root), \
                patch.object(connection, "check_access", return_value="2026-12-15"):
            connection.configure("test-only")
            self.assertNotIn(b"test-only", (self.root / "connection.dpapi").read_bytes())
            with self.assertRaises(FileExistsError):
                connection.configure("replacement")
            self.assertEqual(connection.load_client().api_key, "test-only")
            self.assertEqual(len(list(self.root.iterdir())), 1)
