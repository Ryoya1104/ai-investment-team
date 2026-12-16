import unittest
from copy import deepcopy
from dataclasses import replace

from exit_budget import compare, resize
from exit_replay import Rules
from swing.account import simulate_account
from swing.backtest import BENCHMARK_CODE
from swing.sizing import SizingParams
from tests.test_candidate_order import fixture


class ExitBudgetTest(unittest.TestCase):
    def setUp(self):
        self.data, self.days, self.records = fixture()
        self.rules = Rules(5, 10, 14, 2)
        self.payments = {code: {} for code in self.data}

    def compare(self):
        return compare(self.data, self.days, self.records, self.payments, self.rules, 3, {})

    def test_minimum_lot_and_released_buying_power(self):
        self.records[2].picks[0].limit = 1100
        self.records[2].picks[0].code = "22220"
        self.records[2].picks[0].stop = 1050
        self.records[2].picks[0].shares = 100
        self.records[0].picks[0].shares = 200
        bars = self.data["11110"]
        bars[23] = replace(bars[23], h=1120, l=1060, c=1100, o=1100)
        bars[24:] = [replace(b, o=1100, h=1120, l=1060, c=1100) for b in bars[24:]]
        before = deepcopy(self.records)
        report = self.compare()
        original, fixed = (report["accounts"][k]["means"] for k in ("original", "fixed"))
        self.assertEqual(original["fills"], 1)
        self.assertEqual(fixed["fills"], 2)
        self.assertEqual(fixed["open"], 1)
        self.assertEqual(self.records, before)
        self.assertEqual(report["benchmark"], 0)

    def test_skips_below_lot_and_recalculates_shares(self):
        rows, excluded = resize(self.data, self.records, self.rules, SizingParams(), "fixed")
        self.assertEqual(excluded, 1)
        self.assertFalse(rows[2].picks)
        self.assertEqual(rows[0].picks[0].shares, 100)
        self.assertEqual(self.compare()["accounts"]["fixed"]["means"]["net"], -50)
        self.rules = Rules(10, 10, 14, 2)
        self.assertEqual(self.compare()["accounts"]["fixed"], dict(excluded=3, missing=3))

    def test_rejects_changed_entry_and_unverified_benchmark(self):
        with self.assertRaises(ValueError):
            simulate_account(self.data, self.records, after_fill=lambda s, i, p, r, o: replace(r, fill_price=1))
        bench = self.data[BENCHMARK_CODE]
        bench[-1] = replace(bench[-1], factor=0.5)
        with self.assertRaises(ValueError):
            self.compare()

    def test_fees_dividend_and_drawdown(self):
        self.payments["11110"] = {self.days[2]: 5}
        report = self.compare()["accounts"]["original"]["means"]
        self.assertEqual(report["net"], 450)
        self.assertAlmostEqual(report["drawdown"], 50 / 300000)
