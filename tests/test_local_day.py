import json
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta
from pathlib import Path

from swing.daily_watch import inspect as watch
from swing.local_day import JST, inspect_day, prepare, run_local, save
from swing.synthetic import business_dates


class LocalDayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("daily", "backfill", "meta"):
            (self.root / folder).mkdir()
        days = business_dates("2026-01-05", 85)
        self.day = days[-1]
        self.now = datetime.fromisoformat(self.day + "T16:00").replace(tzinfo=JST)
        codes = [str(i) for i in range(2000, 2100)]
        (self.root / "meta/codes.csv").write_text("code\n" + "\n".join(codes), encoding="utf-8")
        codes.append("1306")
        self.csv = self.root / "daily" / (self.day + ".csv")
        self.head = "date,code,open,high,low,close,volume,value,prev_close,source_date\n"
        self.rows = [f"{self.day},{c},1000,1010,990,1006,200000,200000000,1000,{self.day}\n" for c in codes]
        self.write(self.rows)
        (self.root / "backfill/2026-01-01.csv").write_text(
            "date,code,open,high,low,close,volume\n" +
            "".join(f"{d},{c},1000,1001,999,1000,100000\n" for d in days[:-1] for c in codes),
            encoding="utf-8")

    def write(self, rows):
        self.csv.write_text(self.head + "".join(rows), encoding="utf-8")

    def test_offline_pipeline_repeat_and_conflict(self):
        result = prepare(*inspect_day(self.root, self.now, 1))
        self.assertEqual(result["usable"], 101)
        self.assertTrue(result["tasks"])
        self.assertNotIn("13060", {t["code"] for t in result["tasks"]})
        path = save(self.root, result)
        self.assertEqual(path, save(self.root, result))
        with self.assertRaises(ValueError):
            save(self.root, dict(result, expected=102))

    def test_rss_thousand_yen_converted_once(self):
        self.write([r.replace(",200000000,", ",200000,") for r in self.rows])
        market, _, _ = inspect_day(self.root, self.now, 1000)
        self.assertEqual(market["20000"][-1].value, 200_000_000)
        with self.assertRaisesRegex(ValueError, "売買代金の単位"):
            inspect_day(self.root, self.now, 1)

    def test_block_before_close_and_wrong_units(self):
        for now, scale in ((self.now.replace(hour=15, minute=29), 1), (self.now, 1000)):
            with self.assertRaises(ValueError):
                inspect_day(self.root, now, scale)

    def test_block_old_duplicate_bad_and_missing_etf(self):
        for rows in (self.rows[:-1], self.rows + self.rows[:1],
                     [self.rows[0].replace("," + self.day, ",2026-01-06")] + self.rows[1:],
                     [self.rows[0].replace("1010", "NaN")] + self.rows[1:]):
            self.write(rows)
            with self.assertRaises(ValueError):
                inspect_day(self.root, self.now, 1)

    def status(self):
        path = self.root / "status" / (self.day + ".json")
        return json.loads(path.read_text(encoding="utf-8"))["state"]

    def test_late_arrival_and_safe_repeat(self):
        self.csv.unlink()
        def advance(seconds):
            self.now += timedelta(seconds=seconds)
            if not self.csv.exists():
                self.assertEqual(self.status(), "waiting")
                self.write(self.rows)
        path, _ = run_local(self.root, 1, 1, clock=lambda: self.now, pause=advance)
        self.assertEqual(self.status(), "ready")
        calendar = self.root / "calendar.json"
        calendar.write_text(json.dumps([{"Date": self.day, "HolDiv": "1"}]))
        self.assertEqual(watch(self.root, calendar, self.now, self.now.time()), "ready")
        self.assertEqual(path, run_local(self.root, 1, clock=lambda: self.now)[0])
        self.assertEqual(len(list(path.parent.glob("*.json"))), 1)

    def test_timeout_or_invalid_is_not_a_quiet_day(self):
        self.csv.unlink()
        def advance(seconds):
            self.now += timedelta(seconds=seconds)
        self.assertIsNone(run_local(self.root, 1, 1, clock=lambda: self.now, pause=advance))
        self.assertEqual(self.status(), "missing")
        self.write(self.rows[:-1])
        with self.assertRaises(ValueError):
            run_local(self.root, 1, clock=lambda: self.now)
        self.assertEqual(self.status(), "blocked")
        self.assertFalse((self.root / "research").exists())

    def test_incomplete_csv_recovers_during_wait(self):
        self.write(self.rows[:1])
        start = self.now

        finished = False

        def finish(seconds):
            nonlocal finished
            self.now += timedelta(seconds=seconds)
            if self.now >= start + timedelta(seconds=4) and not finished:
                self.write(self.rows)
                finished = True

        run_local(self.root, 1, 1, clock=lambda: self.now, pause=finish)
        self.assertEqual(self.status(), "ready")
        self.assertLessEqual(self.now, start + timedelta(minutes=1))

    def test_invalid_csv_stops_at_deadline(self):
        self.write(self.rows[:1])
        start = self.now

        def tick(seconds):
            self.now += timedelta(seconds=seconds)

        with self.assertRaises(ValueError):
            run_local(self.root, 1, 1, clock=lambda: self.now, pause=tick)
        self.assertEqual(self.now, start + timedelta(minutes=1))
        self.assertEqual(self.status(), "blocked")
        self.assertFalse((self.root / "research").exists())

    def test_transient_read_failure_recovers(self):
        inputs = inspect_day(self.root, self.now, 1)

        def tick(seconds):
            self.now += timedelta(seconds=seconds)

        with patch("swing.local_day.inspect_day", side_effect=[PermissionError("busy"), inputs]):
            run_local(self.root, 1, 1, clock=lambda: self.now, pause=tick)
        self.assertEqual(self.status(), "ready")

    def test_interrupted_write_can_restart(self):
        result = prepare(*inspect_day(self.root, self.now, 1))
        with patch("swing.record_store._publish", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                save(self.root, result)
        self.assertEqual(list((self.root / "research").iterdir()), [])
        path = save(self.root, result)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["date"], self.day)

    def test_zero_candidates_is_normal(self):
        self.write([r.replace("1006,200000", "1000,200000") for r in self.rows])
        run_local(self.root, 1, clock=lambda: self.now)
        self.assertEqual(self.status(), "no_candidates")
