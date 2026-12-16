import json
import tempfile
import unittest
from copy import deepcopy
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import team_forward as future


def market_days():
    first = date(2024, 7, 31)
    rows = []
    for index in range(future.SPAN + 1):
        day = first + timedelta(days=index)
        holiday = {2: "3", 5: "2"}.get(index)
        rows.append(dict(Date=day.isoformat(), HolDiv=holiday or ("1" if day.weekday() < 5 else "0")))
    return rows


def trial():
    opinion = {"評価": "追跡", "根拠": "T2"}
    rows = {"S01": dict(code="12340", single=opinion, lead=opinion, gate="passed"),
            "S02": dict(code="56780", single=opinion, lead=opinion, gate="outside_budget")}
    return dict(date="2024-07-31", cutoff="2024-08-01T00:45:00+09:00", stopped=True, rows=rows,
                started="2024-08-01T01:00:00+09:00", finished="2024-08-01T01:05:00+09:00",
                single="S01", lead="留保")


def clock():
    return datetime.fromisoformat("2024-08-01T08:59:59+09:00")


class ForwardTest(unittest.TestCase):
    def setUp(self):
        self.base = trial()
        self.rows = market_days()

    def test_calendar_before_open_skips_holiday_trading(self):
        result = future.registration(self.base, list(reversed(self.rows)), clock().isoformat())
        self.assertEqual(result["scheduled"][:2], ["2024-08-01", "2024-08-05"])
        self.assertEqual(len(result["scheduled"]), 20)
        self.assertEqual(result["deadline"], "2024-08-01T09:00:00+09:00")
        self.assertEqual(result["initial"]["lead"], "留保")
        self.assertEqual(result["policy"]["horizons"], [1, 5, 20])
        self.assertTrue(result["initial"]["stopped"])
        for broken in (self.rows[1:], self.rows[:-1] + self.rows[:1],
                       [{**row, "HolDiv": "0"} for row in self.rows],
                       self.rows[:1] + [dict(self.rows[1], HolDiv="X")] + self.rows[2:]):
            with self.assertRaises(ValueError):
                future.registration(self.base, broken, clock().isoformat())

    def test_no_future_or_ineligible_pick(self):
        for late in ("2024-08-01T09:00:00+09:00", "2024-08-01T00:00:00+00:00", "2024-08-01T08:59:00"):
            with self.assertRaises(ValueError):
                future.registration(self.base, self.rows, late)
        for key, value in (("lead", "S02"), ("single", "S03"), ("started", "2024-07-31T14:00:00+09:00"),
                           ("finished", "2024-08-01T10:05:00+09:00")):
            with self.assertRaises(ValueError):
                future.registration({**self.base, key: value}, self.rows, clock().isoformat())
        with self.assertRaises(ValueError):
            future.registration(self.base, self.rows, "2024-08-01T00:59:00+09:00")

    def test_freeze_recheck_and_reject_replacement(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            client = Mock()
            client.return_value._get.return_value = self.rows
            with self.assertRaises(ValueError):
                future.register(target, self.base, clock)
            result, fresh = future.register(target, self.base, clock, client)
            self.assertTrue(fresh)
            for factory in (client, None):
                self.assertEqual(future.register(target, self.base, None, factory), (result, False))
            client.return_value._get.assert_called_once_with("/markets/calendar",
                                                         {"from": self.base["date"], "to": "2024-09-14"})
            changed = deepcopy(self.base)
            changed["single"] = "留保"
            with self.assertRaises(ValueError):
                future.register(target, changed, clock, client)
            file = target / "2024-07-31.json"
            result["policy"]["entry"] = "earlier"
            file.write_text(json.dumps(result), encoding="utf-8")
            with self.assertRaises(ValueError):
                future.load(file)
