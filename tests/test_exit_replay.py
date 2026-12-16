import unittest
from copy import deepcopy
from dataclasses import replace

from exit_replay import Rules, atr_width, evaluate, fixed, simulate
from swing.paper import IfdResult
from tests.test_candidate_order import fixture


def high(*args):
    return "high_first"


def low(*args):
    return "low_first"


class ExitReplayTest(unittest.TestCase):
    def setUp(self):
        self.market, self.days, self.records = fixture()
        self.code = "11110"
        self.series = self.market[self.code]
        self.fill = IfdResult(self.code, True, self.days[1], 1000)
        self.rules = Rules(5, 10, 14, 2)
        self.cash = {c: {} for c in self.market}
        self.i = 21

    def run_fixed(self, path=low):
        return fixed(self.series, self.i, self.fill, self.rules, path)

    def test_crossing_both_exact_levels_and_intraday_entry(self):
        self.series[22] = replace(self.series[22], h=1100, l=950)
        self.assertEqual(self.run_fixed(low).exit_price, 950)
        self.assertEqual(self.run_fixed(high).exit_price, 1100)
        self.series[22] = replace(self.series[22], o=1070)
        self.assertEqual(self.run_fixed(high).reason, "stop")
        self.series[22] = replace(self.series[22], l=990)
        self.assertEqual(self.run_fixed(high).reason, "open")
        self.series[22] = replace(self.series[22], c=1100)
        self.assertEqual(self.run_fixed(high).reason, "take")

    def test_gap_locked_split(self):
        self.series[23] = replace(self.series[23], o=920, h=920, l=920, c=920)
        self.series[24] = replace(self.series[24], o=910, l=900)
        r = self.run_fixed()
        self.assertEqual((r.reason, r.exit_date, r.exit_price), ("gap", self.days[3], 910))
        self.series[23] = replace(self.series[23], o=1110, h=1120, l=900)
        self.assertEqual(self.run_fixed().exit_price, 1110)
        self.series[23] = replace(self.series[23], factor=0.5)
        with self.assertRaises(ValueError):
            self.run_fixed()

    def test_atr_includes_gap_but_never_future_bars(self):
        self.series[21] = replace(self.series[21], ah=530, al=520, ac=525, c=1050)
        self.series[20] = replace(self.series[20], ac=500)
        self.series[22] = replace(self.series[22], ah=99999)
        self.assertEqual(atr_width(self.series, 21, Rules(5, 10, 1, 2)), 120)
        with self.assertRaises(ValueError):
            atr_width(self.series, 10, self.rules)
        with self.assertRaises(ValueError):
            Rules(5, 10, 3, float("inf"))

    def test_net_dividend_ex_day_and_open_mark(self):
        self.cash[self.code] = {self.days[1]: 100, self.days[2]: 2}
        index = {d: i for i, d in enumerate(self.days)}
        self.assertEqual(evaluate(self.run_fixed(), 100, self.cash, index)["net"], 150)
        r = replace(self.fill, exit_date=self.days[2], exit_price=1100, reason="take")
        self.assertAlmostEqual(evaluate(r, 100, self.cash, index)["net"], 10095)

    def test_same_entries_reconcile_and_hold_if_no_fills(self):
        self.cash[self.code] = {self.days[2]: 2}
        self.series[23] = replace(self.series[23], o=1120, h=1150)
        self.records[2].picks = []
        before = deepcopy(self.records)
        result = simulate(self.market, self.days, self.records, self.cash, self.rules, 4)
        self.assertEqual(result["fills"], [1])
        self.assertAlmostEqual(result["means"]["fixed"]["per_fill"], 12094)
        self.assertEqual(result["means"]["original"]["delta"], 0)
        self.assertEqual(self.records, before)
        for r in self.records:
            r.picks = []
        self.assertEqual(simulate(self.market, self.days, self.records, self.cash, self.rules, 2),
                         dict(status="no_fills", missing=2))
