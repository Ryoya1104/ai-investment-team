import unittest
from copy import deepcopy
from dataclasses import replace

import weekly_trials
from pullback_study import combine, compare, experiment, pullbacks, rebound
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.indicators import sma
from swing.paper import DayRecord, Pick
from swing.synthetic import business_dates, make_market
from tests.test_candidate_order import fixture


class PullbackTests(unittest.TestCase):
    def setUp(self):
        self.code = "11110"
        self.days = business_dates("2025-01-06", 100)
        self.data = {}
        for code in (BENCHMARK_CODE, self.code):
            bars = []
            for i, d in enumerate(self.days):
                p = 900 + i
                bars.append(Bar(d, code, p, p+2, p-2, p, 1e6, p*1e6, p, p+2, p-2, p, 1e6))
            self.data[code] = bars
        self.stock = self.data[self.code]

    def touch(self, i):
        line = sma(self.stock, i - 1, 25)
        self.stock[i] = replace(self.stock[i], al=line, l=line)

    def test_rebound_requires_prior_trend_and_close_above_previous(self):
        self.assertFalse(rebound(self.stock, 82))
        self.touch(82)
        self.assertTrue(rebound(self.stock, 82))
        self.stock[82] = replace(self.stock[82], c=self.stock[81].c, ac=self.stock[81].ac)
        self.assertFalse(rebound(self.stock, 82))
        self.stock[81] = replace(self.stock[81], c=950, ac=950)
        self.stock[82] = replace(self.stock[82], l=945, al=945)
        self.assertFalse(rebound(self.stock, 82))
        self.assertFalse(rebound(self.stock, 5))

    def test_first_of_run_only_and_future_price_not_used(self):
        for i in (81, 82, 85):
            self.touch(i)
        rows = pullbacks(self.data, self.days[81:87])
        self.assertEqual([len(r.picks) for r in rows], [1, 0, 0, 0, 1, 0])
        self.assertEqual(rows[1:], pullbacks(self.data, self.days[82:87]))
        self.stock[87] = replace(self.stock[87], ac=0)
        self.assertEqual(rows, pullbacks(self.data, self.days[81:87]))

    def test_market_filter_and_capital_still_apply(self):
        self.touch(83)
        bench = self.data[BENCHMARK_CODE]
        bench[83] = replace(bench[83], ac=400)
        self.assertFalse(pullbacks(self.data, self.days[83:])[0].picks)
        self.stock[83] = replace(self.stock[83], c=3500)
        self.assertFalse(rebound(self.stock, 83))

    def test_keep_existing_priority_and_remove_overlap(self):
        a, b, c = (Pick(k, "buy") for k in ("33330", "22220", "11110"))
        first, second = DayRecord(self.days[0], picks=[a]), DayRecord(self.days[0], picks=[b, c, a])
        merged, extra, overlap = combine([first], [second])
        self.assertEqual(merged[0].picks, [a, c, b])
        self.assertEqual(first.picks, [a])
        self.assertEqual(overlap, 1)
        self.assertEqual(extra, {(first.date, b.code), (first.date, c.code)})
        with self.assertRaises(ValueError):
            combine([first], [replace(second, date=self.days[1])])
        with self.assertRaises(ValueError):
            combine([first], [replace(second, picks=[c, c])])

    def test_extra_fill_can_displace_a_later_order_and_requires_coverage(self):
        market, days, proposal = fixture()
        proposal[0].picks = proposal[0].picks[:1]
        base = deepcopy(proposal)
        base[0].picks = []
        proposal[2].picks = []
        result = compare(market, days, base, proposal, 2)
        self.assertEqual(result["fill_changes"], dict(extra_fills=1, displaced=1, gained_existing=0))
        with self.assertRaisesRegex(ValueError, "11110"):
            compare(market, days, base, proposal, 2, {BENCHMARK_CODE: {}, "33330": {}})

    def test_existing_baseline_and_frozen_history(self):
        market = make_market(8, 185, seed=11)
        dates = market[BENCHMARK_CODE]
        args = market, dates[90].date, dates[-2].date
        res = experiment(*args, paths=5)
        self.assertEqual(res["accounts"]["base"], weekly_trials.experiment(*args, paths=5)["accounts"]["base"])
        dates[-1] = replace(dates[-1], ac=10000)
        self.assertEqual(experiment(*args, paths=5), res)
