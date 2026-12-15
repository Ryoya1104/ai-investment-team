import unittest

from swing import dividends
from swing.account import Account, Trade
from swing.compare import Costs
from swing.paper import IfdResult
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

    def test_costs_count_only_executed_legs(self):
        account = Account(300000)
        costs = Costs(fee_yen=10, slippage_bps=10, ai_yen=150)
        account.trades.append(Trade("A", "d", 100, IfdResult("A", False)))
        self.assertEqual(costs.estimate(account), 0)
        account.trades.append(Trade("B", "d", 100, IfdResult("B", True, "e", 1000, reason="open")))
        self.assertEqual(costs.estimate(account), 110)
        account.trades.append(Trade("C", "d", 100, IfdResult("C", True, "e", 1000, "f", 950, "stop")))
        self.assertEqual(costs.estimate(account), 325)
        self.assertEqual(costs.estimate(account, ai=True), 475)
        self.assertEqual(Costs().estimate(account, ai=True), 0)

    def test_invalid_costs_and_unmatched_ai_budget(self):
        for rate in (-1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                Costs(slippage_bps=rate)
        days, market = fixture(1200)
        with self.assertRaises(ValueError):
            compare(market, days[0], days[-1], costs=Costs(ai_yen=100))

    def test_net_curve_charges_on_each_execution_day(self):
        acct = Account(10000, [("a", 10000), ("b", 10500), ("c", 10000)])
        acct.trades.append(Trade("A", "a", 10, IfdResult("A", True, "b", 100, "c", 90, "stop")))
        costs = Costs(fee_yen=10, slippage_bps=100, ai_yen=50)
        net = costs.net_account(acct, ai=True)
        self.assertEqual(net.equity, [("a", 9950), ("b", 10430), ("c", 9911)])
        self.assertAlmostEqual(net.max_drawdown, 1 - 9911 / 10430)
        self.assertEqual(acct.last - net.last, costs.estimate(acct, ai=True))
        self.assertEqual(Costs().net_account(acct).equity, acct.equity)
        self.assertEqual(acct.last, 10000)

    def test_ai_pair_delta_and_no_fill(self):
        days, market = fixture(1200)
        recs = [DayRecord(d) for d in days]
        recs[0].candidates.append(Candidate("11110", ["trend"]))
        for verdict, expected in [("recommend", "-123円"), ("not_recommend", "評価保留")]:
            recs[0].verdicts = [Verdict("11110", "trend", verdict)]
            result = compare(market, days[0], days[-1], recs, Costs(ai_yen=123))
            self.assertIn("AI推薦の控除後差額 " + expected, result)
            self.assertIn("1306との差", result)

    def test_missing_data_during_position_or_benchmark(self):
        days, market = fixture(1200)
        with self.assertRaises(ValueError):
            compare(dict(market, **{"11110": market["11110"][:-1]}), days[0], days[-1])
        del market[BENCHMARK_CODE][-2]
        with self.assertRaises(ValueError):
            compare(market, days[0], days[-1])

    def test_ex_date_entitlement_and_reinvestment_excluded(self):
        acct = Account(10000, [(d, 10000) for d in "abcd"])
        acct.trades = [Trade("11110", "a", 100, IfdResult("11110", True, "b", 10, "c", 9, "stop"))]
        payments = {"11110": {"b": 10, "c": 2, "d": 3}}
        self.assertEqual(dividends.credit(acct, payments).equity,
                         [("a", 10000), ("b", 10000), ("c", 10200), ("d", 10200)])
        self.assertEqual(acct.last, 10000)
        with self.assertRaises(ValueError):
            dividends.credit(acct, {})

    def test_benchmark_and_stock_both_include_income(self):
        days, market = fixture(1200)
        rows = {BENCHMARK_CODE: [{"ex_date": days[0], "yen": 15}, {"ex_date": days[2], "yen": 12}],
                "11110": [{"ex_date": days[2], "yen": 3}]}
        data = dict(start=days[0], end=days[-1], source="fixture", payments=rows)
        before = compare(market, days[0], days[-1])
        result = compare(market, days[0], days[-1], distributions=data)
        self.assertIn("1306の騰落率 +1.00%", result)
        self.assertIn("配当・分配金込み", result)
        shares = portfolios(market, days)[FIXED][0].picks[0].shares
        self.assertIn(f"+{shares * 3:,}円", result)
        self.assertEqual(before, compare(market, days[0], days[-1]))
        with self.assertRaises(ValueError):
            compare(market, days[0], days[-1], distributions=dict(data, payments={BENCHMARK_CODE: []}))
        market[BENCHMARK_CODE][-1] = replace(market[BENCHMARK_CODE][-1], factor=0.5)
        with self.assertRaises(ValueError):
            compare(market, days[0], days[-1], distributions=data)

    def test_dividend_data_rejected_when_ambiguous(self):
        days, _ = fixture(1200)
        event = {"ex_date": days[1], "yen": 1}
        for rows in ([event, event], [dict(event, ex_date="2020-01-01")],
                     [dict(event, yen=float("nan"))], [dict(event, yen=True)], None):
            data = dict(start=days[0], end=days[-1], source="fixture", payments={BENCHMARK_CODE: rows})
            with self.assertRaises(ValueError):
                dividends.validate(data, days)
        with self.assertRaises(ValueError):
            dividends.validate(dict(data, payments={"11110": []}), days)
        with self.assertRaises(ValueError):
            dividends.validate(dict(data, start="2020-01-01", payments={BENCHMARK_CODE: []}), days)

    def test_break_even_counts_fees_ai_and_turnover(self):
        a = Account(100000, [("a", 100100)])
        costs = Costs(fee_yen=10, ai_yen=30)
        self.assertIsNone(costs.break_even(a))
        a.trades = [Trade("A", "a", 100, IfdResult("A", True, "a", 100, "b", 101, "stop"))]
        self.assertAlmostEqual(costs.break_even(a), 80 / 2.01)
        self.assertAlmostEqual(costs.break_even(a, ai=True), 50 / 2.01)
        self.assertLess(Costs(fee_yen=51).break_even(a), 0)
        a.trades[0].result = IfdResult("A", True, "a", 100, "b", 101, "split")
        self.assertIsNone(costs.break_even(a))

    def test_screen_explanation_uses_only_period_and_excludes_etf(self):
        days, market = fixture(1500)
        result = compare(market, days[0], days[-1], order="high_first")
        self.assertIn("100株で損失の上限を超える 3件", result)
        self.assertIn("高値先", result)
        self.assertIn("候補1件 → 見送り0件、未約定0件、未判定0件、分割除外0件、約定1件", result)
        with self.assertRaises(ValueError):
            compare(market, days[0], days[-1], order="other")

    def test_mixed_paths_repeatable_and_future_independent(self):
        days, market = fixture(1200)
        original = compare(market, days[0], days[1])
        mixed = compare(market, days[0], days[1], paths=8)
        self.assertTrue(mixed.startswith(original))
        self.assertIn("赤字0/8", mixed)
        self.assertIn("高値突破単独　評価保留", mixed)
        market["00010"] = [replace(market["11110"][-1], code="00010")]
        self.assertEqual(mixed, compare(market, days[0], days[1], paths=8))
        with self.assertRaises(ValueError):
            compare(market, days[0], days[1], paths=-1)

    def test_order_selected_per_day(self):
        from swing.paper import simulate_ifd
        days, market = fixture(1200)
        s = market["11110"]
        s[-1] = replace(s[-1], o=1260, h=1300, l=1240, c=1280)
        result = simulate_ifd(s, 79, 1200, 1150, 50,
                              lambda code, day: "high_first" if day == days[-1] else "low_first")
        self.assertEqual((result.reason, result.exit_price), ("stop", 1250))
        self.assertEqual(simulate_ifd(s, 79, 1200, 1150, 50).reason, "open")
