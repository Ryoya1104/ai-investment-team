import unittest
from dataclasses import replace

from earnings_audit import account_check, audit, stability
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.synthetic import business_dates


def event(code, release, ret, kept):
    stats = dict(stock=ret, text=ret if kept else 0)
    return dict(code=code, release=release, numeric=True, kept=kept, **{"5": stats, "20": stats})


class EarningsAuditTest(unittest.TestCase):
    def setUp(self):
        self.days = business_dates("2026-01-05", 40)
        self.data = {code: [Bar(d, code, 990, 1000, 980, 990, 100000, 99000000,
                               990, 1000, 980, 990, 100000) for d in self.days]
                     for code in (BENCHMARK_CODE, "11110", "22220")}

    def test_drop_whole_firm_and_enumerate_ties(self):
        rows = [event("1111", "2026-06-01", -0.1, False),
                event("1111", "2026-09-01", -0.1, False),
                event("2222", "2026-09-01", 0.1, False),
                event("3333", "2026-09-01", 0.1, True)]
        result = stability(rows, 20)
        self.assertAlmostEqual(result["delta"], 0.025)
        self.assertAlmostEqual(result["excluded"]["1111"], -0.05)
        self.assertEqual(result["combinations"], 4)
        self.assertEqual(result["at_least"], 2)
        self.assertEqual(result["months"]["2026-09"], 0)

    def test_no_fills_not_an_improvement(self):
        rows = [event("1111", self.days[10], -0.1, False)]
        report = audit(dict(rows=rows, date=self.days[-1]), self.data)
        self.assertIsNone(report["stability"]["20"]["excluded"]["1111"])
        for data in report["accounts"].values():
            self.assertEqual(data["numeric"]["filled"], 1)
            self.assertEqual(data["text"]["review"], 1)
            self.assertIsNone(data["delta_yen"])

    def test_same_day_competition_and_future_cutoff(self):
        rows = [event("2222", self.days[10], 0.1, True), event("1111", self.days[10], -0.1, False)]
        spec = dict(rows=rows, date=self.days[-2])
        before = audit(spec, self.data)
        result = before["accounts"]["low_first"]
        self.assertEqual(result["numeric"]["capacity"], 1)
        self.assertEqual(result["text"]["capacity"], 0)
        self.assertEqual(result["delta_yen"], 0)
        self.data["22220"][-1] = replace(self.data["22220"][-1], c=1)
        self.assertEqual(before, audit(spec, self.data))
        del self.data["11110"][12]
        with self.assertRaises(ValueError):
            audit(spec, self.data)

    def test_reject_insufficient_history(self):
        with self.assertRaises(ValueError):
            account_check(self.data, [event("1111", self.days[1], 0.1, True)],
                          self.days, False, "low_first")
