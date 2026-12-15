from dataclasses import replace
import unittest

from dividend_replay import experiment as dividend_replay
from exposure_review import COMPONENTS, decompose, experiment, same_days, summarize
from swing.account import Account, Trade
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar, readjust
from swing.paper import IfdResult
from swing.synthetic import business_dates, make_market


class ExposureTests(unittest.TestCase):
    def setUp(self):
        self.days = business_dates("2025-03-03", 5)
        self.code = "11110"
        self.positions = {d: i for i, d in enumerate(self.days)}
        self.rows = {c: {d: Bar(d, c, 100, 120, 90, close, 100, 100 * close, 100, 120, 90, close, 100)
                         for d in self.days}
                     for c, close in ((BENCHMARK_CODE, 105), (self.code, 110))}

    def test_same_dates_separate_price_costs_and_dividends(self):
        d = self.days
        tr = Trade(self.code, d[0], 100, IfdResult(self.code, True, d[1], 100, d[2], 108, "stop"))
        acct = Account(30000, [(t, 30000 if t < d[2] else 30800) for t in d], [tr])
        payments = {BENCHMARK_CODE: {d[1]: 10, d[2]: 1}, self.code: {d[1]: 9, d[2]: 2, d[3]: 30}}
        row = decompose(acct, self.rows, self.positions, payments, .15)
        self.assertAlmostEqual(row["exposure"], 1 / 6)
        self.assertAlmostEqual(row["buy_hold"], 4500)
        self.assertAlmostEqual(row["scaled"], 750)
        self.assertAlmostEqual(row["matched_etf"], 600)
        self.assertAlmostEqual(row["matched_etf_cost"], 10.25)
        self.assertAlmostEqual(row["matched_net_gap"], 989.6 - 589.75)
        self.assertAlmostEqual(row["matched_stocks"], 1200)
        self.assertAlmostEqual(row["gross"], 1000)
        self.assertAlmostEqual(row["execution"], -200)
        self.assertAlmostEqual(row["costs"], -10.4)
        self.assertAlmostEqual(row["net"], 989.6)
        self.assertAlmostEqual(sum(row[k] for k in COMPONENTS), row["net"] - 4500)

    def test_same_day_and_open_position_count_their_last_day_once(self):
        d = self.days
        trades = [Trade(self.code, d[0], 100, IfdResult(self.code, True, d[1], 100, d[1], 99, "gap")),
                  Trade(self.code, d[1], 100, IfdResult(self.code, True, d[2], 100, d[4], 110, "open"))]
        account = Account(30000, [(t, 30900) for t in d], trades)
        row = decompose(account, self.rows, self.positions, {BENCHMARK_CODE: {}, self.code: {}}, 0)
        self.assertEqual(row["fills"], 2)
        self.assertAlmostEqual(row["exposure"], 1 / 3)
        self.assertAlmostEqual(row["costs"], -(100 + 99 + 100) * .05)
        self.assertAlmostEqual(row["matched_etf_cost"], (100 + 105 + 100) * .05)
        self.assertEqual(row["gross"], 900)

    def test_cash_uses_units_on_ex_date_when_benchmark_splits(self):
        d = self.days
        bars = list(self.rows[BENCHMARK_CODE].values())
        for i in range(3, 5):
            bars[i] = replace(bars[i], o=50, c=55, factor=.5 if i == 3 else 1)
        data = {b.date: b for b in readjust(bars)}
        cash = {d[0]: 99, d[2]: 2, d[4]: 3}
        self.assertAlmostEqual(same_days(data, cash, d[0], d[-1]), (55 * 2 + 2 + 3 * 2) / 100 - 1)
        self.assertAlmostEqual(same_days(data, cash, d[3], d[-1]), (55 + 3) / 50 - 1)

    def test_missing_fills_hold_entire_summary(self):
        self.assertEqual(summarize([dict(fills=0), dict(fills=1)]), dict(status="no_fills", missing=1))

    def test_median_matches_existing_price_and_income_replay(self):
        market = make_market(12, 190, seed=39)
        days = [b.date for b in market[BENCHMARK_CODE]][90:]
        cash = dict(start=days[0], end=days[-1], as_of=days[-1], basis="unadjusted_cash", source="架空",
                    payments={c: [] for c in market}, coverage={
                        c: dict(state="none", url="https://example.org/empty", note="架空の無配") for c in market})
        args = market, days[0], days[-1]
        result = experiment(*args, cash=cash, paths=4)
        prior = dividend_replay(*args, cash=cash, paths=4)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["median_net"], prior["base"]["total"]["profit"])
        means = result["means"]
        self.assertAlmostEqual(sum(means[k] for k in COMPONENTS), means["net"] - means["buy_hold"])
        self.assertEqual(result, experiment(*args, cash=cash, paths=4))
