import unittest
from copy import deepcopy
from dataclasses import replace

from earnings_window import check_day, compare, delayed_orders, experiment, schedules
from swing.account import Account
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.synthetic import business_dates


class EntryWindowTests(unittest.TestCase):
    def setUp(self):
        self.dates = business_dates("2025-04-01", 50)
        self.market = {c: [self.bar(c, d) for d in self.dates] for c in ("11110", "22220", BENCHMARK_CODE)}
        self.days = self.dates[20:]
        self.stock = self.market["11110"]
        self.row = dict(code="1111", release=self.days[0], numeric=True, kept=False)

    @staticmethod
    def bar(code, d, price=1000, low=990):
        return Bar(d, code, price, price+2, low, price, 1e5, price*1e5,
                   price, price+2, low, price, 1e5)

    def delay(self, sessions):
        i = 10 + sessions
        self.stock[i] = self.bar("11110", self.dates[i], low=880)

    def test_risk_and_capital_rejections_are_distinct(self):
        cases = [(1000, 944.5, "ready"), (1000, 943.5, "risk"), (3000, 2990, "ready"),
                 (3100, 3090, "cash"), (3100, 3000, "both"), (10, 10, "invalid_levels")]
        for price, low, expected in cases:
            bars = [self.bar("11110", d, price, low) for d in self.dates]
            info, pick = check_day(bars, 20)
            self.assertEqual(info["status"], expected)
            self.assertEqual(bool(pick), expected == "ready")
        with self.assertRaisesRegex(ValueError, "履歴"):
            check_day(self.stock, 8)

    def test_last_decision_day_and_no_lookahead(self):
        self.delay(4)
        args = self.market, self.days, [self.row]
        base, extended, extra, trace = schedules(*args)
        self.assertEqual(extra, {(self.days[4], "11110")})
        self.assertFalse(any(r.picks for r in base))
        self.assertEqual(trace[0]["order_day"], self.days[5])
        self.assertEqual(len(trace[0]["checks"]), 5)
        self.assertEqual(len(extended[4].picks), 1)
        self.stock[25] = self.bar("11110", self.days[5], 1100, 1090)
        self.assertEqual(schedules(*args), (base, extended, extra, trace))
        result = compare(*args, paths=3)
        self.assertEqual(result["signals"][0]["outcomes"], {"unfilled": 3})
        self.assertIsNone(result["accounts"]["window"]["profit"])
        self.assertEqual(result["accounts"]["window"]["comparison"]["status"], "no_fills")

    def test_too_late_and_insufficient_sessions(self):
        self.delay(5)
        base, extended, extra, trace = schedules(self.market, self.days, [self.row])
        self.assertFalse(extra)
        self.assertEqual(base, extended)
        self.assertIsNone(trace[0]["signal"])
        with self.assertRaisesRegex(ValueError, "5営業日"):
            schedules(self.market, self.days[:5], [self.row])

    def test_new_release_has_priority_and_no_retry_after_rejection(self):
        self.delay(1)
        second = dict(self.row, code="2222", release=self.days[1])
        args = self.market, self.days, [second, self.row]
        _, extended, _, _ = schedules(*args)
        self.assertEqual([p.code for p in extended[1].picks], ["22220", "11110"])
        result = compare(*args, paths=3)
        self.assertEqual(result["signals"][0]["outcomes"], {"1日に新しく買う数の上限": 3})
        self.assertEqual(result["fill_changes"]["added"], 0)
        self.assertEqual(result["accounts"]["base"]["profit"], result["accounts"]["window"]["profit"])

    def test_only_wait_when_first_slip_cannot_be_made(self):
        self.stock[21] = self.bar("11110", self.days[1], 1100, 1090)
        result = compare(self.market, self.days, [self.row], paths=2)
        self.assertEqual(result["added_signals"], 0)
        self.assertEqual(len(result["signals"][0]["checks"]), 1)
        self.assertEqual(result["accounts"]["window"]["fills"], 0)
        with self.assertRaisesRegex(ValueError, "重なり"):
            schedules(self.market, self.days, [self.row, dict(self.row, release=self.days[2])])

    def test_arms_and_fills_are_on_same_paths(self):
        self.delay(1)
        before = deepcopy(self.market)
        row = dict(self.row, code="2222", release=self.days[11], kept=True)
        report = dict(date=self.days[-1], rows=[self.row, row], bps=5)
        a, b = ("1111", self.days[0]), ("2222", self.days[11])
        args = report, self.market, {a: 0, b: 1}, {a: "up", b: "unavailable"}
        result = experiment(*args, paths=3)
        self.assertEqual(experiment(*args, paths=3), result)
        self.assertEqual(self.market, before)
        up = result["arms"]["upward"]
        self.assertEqual(up["signals"][0]["outcomes"], {"filled": 3})
        self.assertEqual(up["accounts"]["window"]["comparison"]["status"], "no_fills")
        self.assertEqual(result["arms"]["growth"]["added_signals"], 1)
        self.assertEqual(result["arms"]["positive"], result["arms"]["text"])
        with self.assertRaisesRegex(ValueError, "対象"):
            experiment(*args[:3], {a: "up"}, paths=2)
        with self.assertRaisesRegex(ValueError, "不足"):
            delayed_orders(Account(300000), {a})
        with self.assertRaises(ValueError):
            compare(self.market, self.days, [], True)
