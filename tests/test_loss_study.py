import unittest
from dataclasses import replace

from swing.account import Account, Trade, simulate_account
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.compare import Costs, compare
from swing.loss_study import breakdown, market_gate
from swing.paper import DayRecord, IfdResult, Pick
from swing.synthetic import business_dates, make_market


class LossStudyTest(unittest.TestCase):
    def setUp(self):
        days = business_dates("2025-01-06", 30)
        self.rows = [Bar(d, "11110", 1000, 1005, 990, 1000, 100000, 100000000,
                         1000, 1005, 990, 1000, 100000) for d in days]
        self.market = {"11110": self.rows, BENCHMARK_CODE: [replace(b, code=BENCHMARK_CODE) for b in self.rows]}
        self.records = [DayRecord(d, picks=[Pick("11110", "buy", 1000, 950, 50, 100)]) for d in days[-4:]]

    def test_only_held_code_is_blocked_and_can_reenter_after_exit(self):
        self.rows[-2] = replace(self.rows[-2], l=940)
        self.assertEqual(len(simulate_account(self.market, self.records).trades), 4)
        a = simulate_account(self.market, self.records, single_per_code=True)
        self.assertEqual([t.signal_date for t in a.trades], [self.records[i].date for i in (0, 2)])
        self.assertEqual([r[2] for r in a.skipped], ["同じ銘柄を保有中"] * 2)

    def test_unfilled_order_does_not_block_retry(self):
        self.rows[-3] = replace(self.rows[-3], o=1020, l=1010, h=1030, c=1020)
        a = simulate_account(self.market, self.records, single_per_code=True)
        self.assertFalse(a.trades[0].result.filled)
        self.assertTrue(a.trades[1].result.filled)

    def test_gate_only_uses_information_through_signal_close(self):
        bench = self.market[BENCHMARK_CODE]
        bench[-3] = replace(bench[-3], ac=1010)
        before = market_gate(bench, self.records)
        self.assertEqual([len(r.picks) for r in before], [0, 1, 0, 0])
        bench[-1] = replace(bench[-1], ac=1100)
        self.assertEqual(market_gate(bench, self.records)[:-1], before[:-1])
        self.assertTrue(self.records[0].picks)
        with self.assertRaises(ValueError):
            market_gate(bench[-4:], self.records)

    def test_cash_reconciliation(self):
        a = Account(10000, [("a", 10000), ("b", 10010), ("c", 10030)], [
            Trade("A", "a", 10, IfdResult("A", True, "a", 100, "b", 110, "stop")),
            Trade("B", "a", 10, IfdResult("B", True, "a", 100, "b", 90, "gap")),
            Trade("C", "a", 10, IfdResult("C", True, "b", 100, "c", 102, "open"))])
        report = breakdown(a, Costs(fee_yen=2), {"A": {"b": 1}, "B": {}, "C": {}})
        self.assertEqual((report.wins, report.losses, report.mark, report.income, report.expense),
                         (100, -100, 20, 10, 10))
        self.assertEqual(report.net, 20)
        with self.assertRaises(ValueError):
            breakdown(a, Costs(), None)

    def test_research_is_opt_in(self):
        m = make_market(seed=5)
        ds = [b.date for b in m[BENCHMARK_CODE]]
        normal = compare(m, ds[24], ds[-1])
        result = compare(m, ds[24], ds[-1], paths=3, loss_study=True)
        self.assertIn("同一銘柄の追加なし", result)
        self.assertIn("同一試行の損益差", result)
        self.assertEqual(normal, compare(m, ds[24], ds[-1]))
        self.assertNotIn("同一銘柄の追加なし", normal)
