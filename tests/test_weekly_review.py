import unittest
from dataclasses import replace

from swing.account import Account, Trade
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.compare import Costs
from swing.paper import IfdResult
from swing.synthetic import business_dates, make_market
from weekly_review import account_weeks, review, week


class WeeklyTest(unittest.TestCase):
    def setUp(self):
        self.days = business_dates("2025-12-25", 8)
        self.data = {c: [Bar(d, c, 100, 112, 90, 102, 10, 1020, 100, 112, 90, 102, 10)
                         for d in self.days] for c in (BENCHMARK_CODE, "11110")}

    def test_carry_and_round_trip(self):
        d = self.days
        result = IfdResult("11110", True, d[1], 100, d[2], 99, "stop")
        trade = Trade("11110", d[0], 100, result)
        acct = Account(300000, list(zip(d, [300000, 300200] + [299900] * 6)), [trade])
        rows = account_weeks(acct, self.data, d, Costs(fee_yen=1, slippage_bps=5))["weeks"]
        self.assertAlmostEqual(rows["2025-W52"]["net"], 194)
        self.assertAlmostEqual(rows["2026-W01"]["net"], -305.95)
        self.assertEqual(rows["2026-W01"]["exits"], 1)
        self.assertEqual(rows["2025-W52"]["fills"], 1)
        acct.equity[1] = (d[1], 300199)
        with self.assertRaises(ValueError):
            account_weeks(acct, self.data, d)

    def test_only_matured_skips_and_unfilled(self):
        d = self.days
        failed = Trade("11110", d[1], 100, IfdResult("11110", False, reason="not_filled"))
        acct = Account(300000, [(day, 300000) for day in d], [failed],
                       [(d[0], "11110", "枠"), (d[4], "11110", "枠")])
        weeks = account_weeks(acct, self.data, d)["weeks"]
        self.assertEqual(weeks[week(d[0])]["opportunities"], [])
        self.assertEqual(weeks[week(d[0])]["skipped"], {"枠": 1})
        rows = weeks[week(d[5])]
        self.assertEqual(rows["unfilled"], 1)
        self.assertEqual([x["end"] for x in rows["opportunities"]], d[5:7])
        self.assertAlmostEqual(rows["opportunities"][0]["excess"], -0.00101)
        self.assertEqual(rows["net"], 0)

    def test_later_prices_do_not_change_prior_weeks(self):
        market = make_market(12, 180, seed=39)
        bench = market[BENCHMARK_CODE]
        start = bench[90].date
        j = next(i for i in range(140, 150) if week(bench[i].date) != week(bench[i+1].date))
        early = review(market, start, bench[j].date)
        late = review(market, start, bench[-1].date)
        for order, groups in early["paths"].items():
            for name, data in groups.items():
                other = late["paths"][order][name]["weeks"]
                for w, row in data["weeks"].items():
                    self.assertEqual(row, other[w])
        bench[-1] = replace(bench[-1], c=float("nan"))
        self.assertEqual(review(market, start, bench[j].date), early)
        with self.assertRaises(ValueError):
            review(market, start, bench[-1].date)

    def test_missing_session_stops_run(self):
        market = make_market(2, 160)
        days = market[BENCHMARK_CODE]
        del market["10000"][107]
        with self.assertRaises(ValueError):
            review(market, days[80].date, days[-1].date)
