from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import light_day
import team_monthly as monthly
from swing.record_store import save_once


class Market(light_day.Demo):
    def __init__(self):
        super().__init__()
        self.requests = []
        self.interrupt = None

    def _get(self, path, params):
        if path == "/markets/calendar":
            first, last = (date.fromisoformat(params[k]) for k in ("from", "to"))
            return [dict(Date=d.isoformat(), HolDiv=int(d.weekday() < 5))
                    for d in (first+timedelta(days=i) for i in range((last-first).days+1))]
        if params["date"] == self.interrupt and path.endswith("daily"):
            raise ConnectionError()
        self.requests.append((path, params["date"]))
        return super()._get(path, params)


class MonthlyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = self.root / "monthly"
        self.daily = self.root / "regular"
        self.start, self.end = date(2024, 6, 1), date(2024, 7, 31)
        self.market = Market()
        self.plan = monthly.plan(self.store, self.start, self.end, None, self.market)

    def test_calendar_and_prior_coincidence(self):
        self.assertEqual(self.plan["dates"], ["2024-06-03", "2024-07-01"])
        self.assertEqual(self.plan["calendar"][99], "2024-06-03")
        self.assertEqual(self.plan, monthly.plan(self.store, self.start, self.end, None))
        rows = self.plan["exchange_calendar"]
        special = monthly.schedule(self.start, self.end, rows, ["2024-07-01", "2024-07-10"])
        self.assertEqual(special["overlap"], ["2024-07-01"])
        for bad in (rows[::-1], rows[1:], rows+rows[-1:], [dict(rows[0], HolDiv="7")]+rows[1:]):
            with self.assertRaises(ValueError):
                monthly.schedule(self.start, self.end, bad, [])
        with self.assertRaises(ValueError):
            monthly.schedule(self.start+timedelta(days=1), self.end, rows, [])
        with self.assertRaises(ValueError):
            monthly.plan(self.store, date(2024, 7, 1), self.end, None)

    def test_missing_only_and_no_changes_on_resume(self):
        day = self.plan["calendar"][0]
        original = {}
        for folder, path in (("master", "/equities/master"), ("bars", "/equities/bars/daily")):
            raw = self.market._get(path, {"date": day})
            file = save_once(self.daily / folder, day, dict(date=day, rows=raw), indent=None)
            original[file] = file.read_bytes()
        self.market.requests.clear()
        args = self.market, self.daily, self.store, self.plan, lambda: self.market.now
        self.market.interrupt = self.plan["calendar"][3]
        with self.assertRaises(ConnectionError):
            monthly.acquire(*args, min_stocks=30)
        self.assertFalse((self.store / "audit").exists())
        self.market.interrupt = None
        monthly.acquire(*args, min_stocks=30)
        self.assertEqual(len(self.market.requests), 2*(len(self.plan["calendar"])-1))
        self.assertEqual(len(set(self.market.requests)), len(self.market.requests))
        self.assertFalse(any(d == day for _, d in self.market.requests))
        for file, raw in original.items():
            self.assertEqual(file.read_bytes(), raw)
        with patch.object(self.market, "_get", side_effect=AssertionError), patch("subprocess.run", side_effect=AssertionError):
            monthly.acquire(*args, min_stocks=30)
            data = monthly.freeze(self.store, self.plan, save=True)
            self.assertEqual(data, monthly.freeze(self.store, self.plan))
        self.assertEqual(list(data["packets"]), self.plan["dates"])
        for d, record in data["packets"].items():
            self.assertEqual(data["calendar"].index(d)-data["calendar"].index(record["start"]), 99)
            for row in record["rows"].values():
                self.assertEqual(set(row["research"]["missing"]), {"news", "fundamental"})
        changed = self.store / "cache" / "bars" / (day+".json")
        changed.write_bytes(changed.read_bytes()+b" ")
        with self.assertRaises(ValueError):
            monthly.verified(self.store, self.plan)

    def test_separate_directory_and_no_silent_early_evaluation(self):
        with self.assertRaises(ValueError):
            monthly.acquire(Mock(), self.daily, self.daily / "sub", self.plan, Mock())
        with self.assertRaises(FileNotFoundError):
            monthly.freeze(self.store, self.plan)
