import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import light_fins
import light_health as health
import light_review
from swing.forward import JST
from swing.record_store import save_once
from tests.test_light_history import filing

MONDAY = "2026-03-16"
TUESDAY = "2026-03-17"
WEDNESDAY = "2026-03-18"
FRIDAY = "2026-03-13"


def at(day, hour, minute):
    return datetime.fromisoformat(day).replace(tzinfo=JST, hour=hour, minute=minute)


class HealthTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def start(self, stamp, dates, *, completed=True, events=None, status="ok", finish=None):
        day = stamp.date().isoformat()
        folder = self.root / "runs" / light_fins.stamp_id(stamp)
        base = dict(date=day, started=stamp.isoformat())
        save_once(folder / "start", day, base, indent=2)
        if completed:
            run = dict(base, finished=(finish or stamp).isoformat(), status=status,
                       target_days=dates, events=events or [])
            save_once(folder, day, run, indent=2)

    def test_first_day_and_after_midnight_on_weekend(self):
        self.start(at(FRIDAY, 22, 52), [FRIDAY])
        self.start(at("2026-03-14", 0, 45) + timedelta(seconds=40), [FRIDAY])
        cutoff = at("2026-03-14", 7, 18)
        data = health.inspect(self.root, cutoff)
        self.assertEqual([s["state"] for s in data["rows"][0]["slots"]],
                         ["before", "before", "before", "same_minute", "waiting"])
        self.assertEqual((data["on_time"], data["missed"]), (1, 0))
        self.assertIn("翌0:45", light_review.timing_report(self.root, cutoff))

    def test_day_without_any_run_backfilled_without_weekend(self):
        self.start(at(FRIDAY, 16, 45), [FRIDAY])
        later = at(TUESDAY, 16, 55)
        events = [dict(kind="prices", date=MONDAY, status="history_shortfall", first_collection=True,
                       checked=later.isoformat(), later_day=True)]
        self.start(later, [FRIDAY, MONDAY, TUESDAY], events=events)
        data = health.inspect(self.root, later)
        self.assertEqual([r["date"] for r in data["rows"]], [TUESDAY, MONDAY, FRIDAY])
        monday = data["rows"][1]
        # 火曜の16:55は月曜の最後の枠には含まない。
        self.assertEqual([s["state"] for s in monday["slots"]], ["missing"] * 5)
        self.assertEqual(data["late"], 1)
        self.assertEqual(data["missed"], 9)
        self.assertIn("後日回収", health.timing(MONDAY, monday["prices"]))
        self.assertIn("+10分", health.label(data["rows"][0]["slots"][0]))

    def test_stopped_and_recovered_same_slot_no_double_count(self):
        self.start(at(MONDAY, 16, 45), [MONDAY])
        self.start(at(MONDAY, 18, 15), [MONDAY], completed=False)
        self.start(at(MONDAY, 18, 30), [MONDAY], status="error")
        self.start(at(MONDAY, 18, 45), [MONDAY], finish=at(MONDAY, 18, 48))
        prior = health.inspect(self.root, at(MONDAY, 18, 46))
        self.assertEqual(prior["rows"][0]["slots"][1]["outcome"], "unfinished")
        after = health.inspect(self.root, at(MONDAY, 18, 48))
        self.assertEqual(after["rows"][0]["slots"][1]["outcome"], "recovered")
        self.assertEqual(after["on_time"], 2)
        self.assertEqual(after["rows"][0]["slots"][2]["state"], "future")

    def test_receipt_independent_of_start_and_failed_overnight_capture(self):
        self.start(at(MONDAY, 16, 45), [MONDAY],
                   events=[dict(kind="prices", date=MONDAY, status="saved")])
        api = Mock()
        api._get.return_value = [filing(DiscDate=MONDAY)]
        light_fins.capture(api, self.root, MONDAY, clock=lambda: at(MONDAY, 18, 20))
        self.start(at(TUESDAY, 0, 45), [MONDAY], status="error")
        light_fins.record_failure(self.root, MONDAY, at(TUESDAY, 0, 46), "empty")
        light_fins.capture(api, self.root, MONDAY, clock=lambda: at(WEDNESDAY, 7, 15))
        with patch("urllib.request.urlopen") as network:
            row = health.inspect(self.root, at(TUESDAY, 1, 0))["rows"][0]
            self.assertEqual(row["prices"]["state"], "unknown")
            self.assertEqual(row["overnight"]["state"], "empty")
            self.assertEqual(row["slots"][3]["outcome"], "error")
            self.assertEqual(health.timing(MONDAY, row["evening"]), "18:20")
            later = health.inspect(self.root, at(WEDNESDAY, 8, 0))["rows"][0]
            self.assertEqual(later["overnight"]["state"], "later")
            network.assert_not_called()

    def test_morning_does_not_count_partial_start_future_or_late_capture_as_ready(self):
        self.start(at(FRIDAY, 20, 15), [FRIDAY])
        stamp = at(MONDAY, 16, 45)
        self.start(stamp, [MONDAY], events=[dict(kind="prices", date=MONDAY, status="received",
                                                 checked=stamp.isoformat(), later_day=False)])
        api = Mock()
        api._get.return_value = [filing(DiscDate=MONDAY)]
        light_fins.capture(api, self.root, MONDAY, clock=lambda: at(MONDAY, 18, 15))
        light_fins.capture(api, self.root, MONDAY, clock=lambda: at(TUESDAY, 7, 31))
        self.assertEqual(sum(health.inspect(self.root, at(TUESDAY, 7, 29))["mornings"].values()), 0)
        self.assertEqual(health.inspect(self.root, at(TUESDAY, 7, 30))["mornings"]["incomplete"], 1)
        self.assertEqual(health.inspect(self.root, at(TUESDAY, 7, 31))["mornings"],
                         dict(ready=0, later=1, unknown=0, incomplete=0))
        self.assertIn("期限後に回収 1日", light_review.timing_report(self.root, at(TUESDAY, 7, 31)))

    def test_morning_accepts_exact_deadline_and_keeps_missed_day(self):
        stamp = at(MONDAY, 16, 45) + timedelta(seconds=30)
        self.start(stamp, [MONDAY], events=[dict(kind="prices", date=MONDAY, status="history_shortfall",
                                                 first_collection=True, checked=stamp.isoformat(), later_day=False)])
        api = Mock()
        api._get.return_value = [filing(DiscDate=MONDAY)]
        light_fins.capture(api, self.root, MONDAY, clock=lambda: at(MONDAY, 18, 15))
        light_fins.capture(api, self.root, MONDAY, clock=lambda: at(TUESDAY, 7, 30))
        self.start(at(WEDNESDAY, 16, 45), [MONDAY, TUESDAY, WEDNESDAY])
        self.assertEqual(health.inspect(self.root, at(WEDNESDAY, 16, 46))["mornings"],
                         dict(ready=1, later=0, unknown=0, incomplete=1))

    def test_damaged_start_rejected_and_last_twenty_only(self):
        dates = []
        stamp = at("2026-02-02", 16, 45)
        while len(dates) < 21:
            if stamp.weekday() < 5:
                dates.append(stamp.date().isoformat())
                self.start(stamp, dates[-20:])
            stamp += timedelta(days=1)
        rows = health.inspect(self.root, stamp)["rows"]
        self.assertEqual(health.inspect(self.root, stamp)["mornings"]["incomplete"], 20)
        self.assertEqual([r["date"] for r in rows], dates[1:][::-1])
        path = next(self.root.glob("runs/*/start/*.json"))
        path.write_bytes(b"{}")
        self.assertIn("照合は保留", light_review.timing_report(self.root, stamp))
