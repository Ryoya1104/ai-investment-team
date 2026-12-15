import unittest
from dataclasses import replace

from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.compare import AI, FIXED, SHOWN, WIDTH, compare, portfolios
from swing.paper import Candidate, DayRecord, Verdict
from swing.synthetic import business_dates


def fixture(price):
    days = business_dates("2026-04-01", 82)
    rows = []
    for i, d in enumerate(days):
        c = price - max(79 - i, 0)
        rows.append(Bar(d, "11110", c, c + 1, c - 2, c, 100000, c * 100000,
                        c, c + 1, c - 2, c, 100000))
    return days[79:], {"11110": rows, BENCHMARK_CODE: [replace(b, code=BENCHMARK_CODE) for b in rows]}


class CompareTest(unittest.TestCase):
    def test_same_loss_limit_with_different_screen(self):
        for price in (1200, 1201, 1500):
            days, market = fixture(price)
            groups = portfolios(market, days)
            self.assertEqual(len(groups[FIXED][0].picks), int(price <= 1200))
            pick, = groups[WIDTH][0].picks
            self.assertLessEqual((pick.limit - pick.stop) * pick.shares, 6000)
            self.assertLessEqual(pick.limit * pick.shares, 300000)
            self.assertFalse(groups[WIDTH][1].picks)

    def test_extreme_width_and_future_independence(self):
        days, market = fixture(1500)
        before = portfolios(market, days)[WIDTH][0]
        rows = market["11110"]
        rows[-1] = replace(rows[-1], al=800, l=800)
        self.assertEqual(before, portfolios(market, days)[WIDTH][0])
        rows[78] = replace(rows[78], al=800, l=800)
        self.assertFalse(portfolios(market, days)[WIDTH][0].picks)

    def test_pair_ai_only_on_matching_candidates(self):
        days, market = fixture(1500)
        recs = [DayRecord(d) for d in days]
        recs[0].candidates.append(Candidate("11110", ["trend"]))
        with self.assertRaises(ValueError):
            portfolios(market, days, recs)
        recs[0].verdicts.append(Verdict("11110", "trend", "not_recommend"))
        groups = portfolios(market, days, recs)
        self.assertTrue(groups[SHOWN][0].picks)
        self.assertFalse(groups[AI][0].picks)
        self.assertIn("評価保留", compare(market, days[0], days[-1], recs))
        with self.assertRaises(ValueError):
            portfolios(market, days, recs[:-1])

    def test_report_ends_at_requested_date(self):
        days, market = fixture(1200)
        before = compare(market, days[0], days[1])
        market["11110"][-1] = replace(market["11110"][-1], c=1)
        self.assertEqual(before, compare(market, days[0], days[1]))
        with self.assertRaises(ValueError):
            compare(market, days[0], "2099-01-01")
