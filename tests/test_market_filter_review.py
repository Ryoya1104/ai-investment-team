from dataclasses import replace
import unittest

from market_filter_review import PARTS, attribution, experiment, income_summary, summarize, with_income
from signal_outcomes import experiment as outcomes
from swing.account import Account, Trade
from swing.backtest import BENCHMARK_CODE
from swing.forward import COSTS
from swing.loss_study import market_gate
from swing.paper import DayRecord, IfdResult, Pick
from swing.synthetic import make_market


class MarketFilterTest(unittest.TestCase):
    d, end = "2025-01-06", "2025-01-07"

    def account(self, fills, skips):
        trades = []
        gross = 0
        for code, shares, exit_price in fills:
            result = IfdResult(code, True, self.end, 100, self.end, exit_price, "stop")
            trades.append(Trade(code, self.d, shares, result))
            gross += shares * (exit_price - 100)
        return Account(300000, [(self.d, 300000), (self.end, 300000 + gross)], trades,
                       [(self.d, code, "上限") for code in skips])

    def test_excluded_loss_unlocked_trade_lost_fill_and_size_change(self):
        a, b, c, d = "10000", "10010", "10020", "10030"
        base = self.account([(a, 100, 95), (b, 100, 102), (c, 200, 105)], [d])
        gated = self.account([(c, 100, 105), (d, 100, 103)], [b])
        all_rows = {(self.d, code): {} for code in (a, b, c, d)}
        kept = {(self.d, code): {} for code in (b, c, d)}
        row = attribution(all_rows, kept, base, gated)
        self.assertEqual(row["fills"], dict.fromkeys(PARTS, 1))
        self.assertEqual((row["base_fills"], row["filtered_fills"]), (3, 2))
        self.assertAlmostEqual(row["excluded"], 500 + 19500 * .0005)
        self.assertAlmostEqual(row["unlocked"], 300 - 20300 * .0005)
        self.assertAlmostEqual(row["lost"], -200 + 20200 * .0005)
        self.assertAlmostEqual(row["shared"], -500 + 20500 * .0005)
        net = COSTS.net_account(gated).last - COSTS.net_account(base).last
        self.assertAlmostEqual(row["delta"], net)
        self.assertAlmostEqual(sum(row[k] for k in PARTS), net)
        with self.assertRaises(ValueError):
            attribution(all_rows, kept, base, replace(gated, skipped=[]))

    def test_missing_fills_remain_pending(self):
        flat = self.account([], [])
        result = attribution({}, {}, flat, flat)
        self.assertEqual(summarize([result]), dict(status="no_fills", missing=1))
        with self.assertRaises(ValueError):
            summarize([])
        self.assertEqual(income_summary([result]), dict(status="no_fills"))

    def test_dividend_difference_on_excluded_and_retained_trades(self):
        a, b = "10000", "10010"
        end = "2025-01-08"

        def held(fills):
            return Account(300000, [(self.end, 300000), (end, 300000)],
                           [Trade(code, self.d, qty, IfdResult(code, True, self.end, 100, end, 100, "open"))
                            for code, qty in fills])

        base, gated = held([(a, 100), (b, 100)]), held([(b, 200)])
        rows = {(self.d, code): {} for code in (a, b)}
        price = attribution(rows, {(self.d, b): {}}, base, gated)
        pay = {a: {end: 5}, b: {self.end: 999, end: 2}}
        total = with_income(base, gated, pay, price)
        self.assertEqual((total["base_income"], total["filtered_income"]), (700, 400))
        self.assertEqual(total["income_delta"], -300)
        self.assertAlmostEqual(total["delta"], price["delta"] - 300)
        self.assertEqual(base.last, 300000)
        self.assertEqual(gated.last, 300000)
        for missing in (a, b):
            with self.assertRaises(ValueError):
                with_income(base, gated, {c: p for c, p in pay.items() if c != missing}, price)
        with self.assertRaises(ValueError):
            with_income(base, gated, pay, dict(price, delta=999))

    def test_cash_option_preserves_all_price_results_and_partial_coverage_is_rejected(self):
        market = make_market(12, 230, seed=21)
        days = [r.date for r in market[BENCHMARK_CODE]]
        start, end = days[90], days[-1]
        cash = dict(start=start, end=end, source="架空", as_of=end, basis="unadjusted_cash",
                    payments={c: [] for c in market},
                    coverage={c: dict(state="none", url="https://example.org/test", note="架空")
                              for c in market})
        result = experiment(market, start, end, paths=3, cash=cash)
        price = experiment(market, start, end, paths=3)
        self.assertEqual(result["summary"], price["summary"])
        self.assertAlmostEqual(result["with_income"]["medians"]["delta"], price["summary"]["median_delta"])
        for row, control in zip(result["paired"], price["paired"]):
            total = row.pop("with_income")
            self.assertEqual(row, control)
            self.assertAlmostEqual(total["delta"], row["delta"])
        with self.assertRaises(ValueError):
            experiment(market, start, end, paths=3, cash=dict(cash, coverage={}))

    def test_same_kept_signals_and_reference_windows_without_future_data(self):
        data = make_market(12, 230, seed=21)
        days = [r.date for r in data[BENCHMARK_CODE]]
        first, stop = days[90], days[190]
        short = experiment(data, first, stop, paths=4)
        full = experiment(data, first, days[-1], paths=4)
        self.assertEqual(short["kept"], outcomes(data, first, stop)["summary"])
        self.assertTrue(short["rejected_days"])
        for field in ("passed_days", "rejected_days"):
            self.assertEqual(short[field], [d for d in full[field] if d <= stop])
        self.assertFalse(set(short["passed_days"]) & set(short["rejected_days"]))
        self.assertEqual(short["rejected"]["5"]["days"] + len(
            [d for d in short["rejected_days"] if d > days[185]]), len(short["rejected_days"]))
        for row in short["paired"]:
            self.assertAlmostEqual(sum(row[k] for k in PARTS), row["filtered"] - row["base"])
        with self.assertRaises(ValueError):
            experiment(data, first, stop, paths=False)

    def test_equal_to_moving_average_excluded(self):
        bench = [replace(b, ac=100) for b in make_market(2, 85)[BENCHMARK_CODE]]
        signal = DayRecord(bench[-1].date, picks=[Pick("10000", "buy")])
        self.assertEqual(market_gate(bench, [signal])[0].picks, [])
        bench[-1] = replace(bench[-1], ac=101)
        self.assertEqual(market_gate(bench, [signal])[0].picks, signal.picks)
