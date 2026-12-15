from dataclasses import replace
import unittest

from signal_outcomes import averages, experiment, reconcile, references
from swing.account import Account, Trade
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.paper import DayRecord, IfdResult, Pick
from swing.synthetic import business_dates, make_market
from weekly_review import review


class OutcomeTest(unittest.TestCase):
    def setUp(self):
        self.days = business_dates("2025-01-06", 21)
        self.a, self.b, self.c = "10000", "10010", "10020"
        self.data = {code: [Bar(day, code, 200, 240, 180, 205, 10, 2050, 100, 120, 90, close, 20)
                            for day in self.days]
                     for code, close in [(self.a, 110), (self.b, 90), (self.c, 103), (BENCHMARK_CODE, 105)]}
        self.records = [DayRecord(d) for d in self.days]
        self.records[0].picks = [Pick(self.a, "buy"), Pick(self.b, "buy")]
        self.records[1].picks = [Pick(self.a, "buy")]

    def signals(self):
        return references(self.data, self.days, self.records)

    def test_next_open_maturity_and_day_weighting(self):
        d = self.days
        # シグナル日の始値や終値は参考騰落率に使わない。
        self.data[self.a][0] = replace(self.data[self.a][0], ao=20, ac=21)
        rows = self.signals()
        first = rows[d[0], self.a]["windows"]["5"]
        self.assertEqual((first["entry"], first["end"]), (d[1], d[5]))
        self.assertAlmostEqual(first["stock"], .10 - 2.10 * .0005)
        self.assertAlmostEqual(first["excess"], first["stock"] - .05)
        self.assertAlmostEqual(first["peer"], .03 - 2.03 * .0005)
        self.assertEqual(rows[d[0], self.b]["peers"], 1)
        self.assertEqual(rows[d[1], self.a]["peers"], 2)
        self.assertNotIn("20", rows[d[1], self.a]["windows"])
        agg = averages(list(rows.values()))
        self.assertEqual((agg["20"]["n"], agg["20"]["days"], agg["20"]["pending"]), (2, 1, 1))
        win, loss = first["stock"], -.10 - 1.90 * .0005
        self.assertAlmostEqual(agg["5"]["per_day"]["stock"], (3 * win + loss) / 4)
        self.assertAlmostEqual(agg["5"]["per_signal"]["stock"], (2 * win + loss) / 3)

    def test_no_other_companies_or_no_observations(self):
        del self.data[self.c]
        summary = averages(list(self.signals().values()))
        self.assertEqual((summary["1"]["n"], summary["1"]["peer_n"], summary["1"]["peer_days"]), (3, 1, 1))
        self.assertIsNone(summary["20"]["per_day"]["peer_gap"])
        self.assertIsNotNone(summary["20"]["per_signal"]["excess"])
        self.assertIsNone(averages([])["1"]["per_day"]["stock"])

    def test_cost_reconciliation_for_open_position_and_closed_trade(self):
        d = self.days
        fill = IfdResult(self.a, True, d[1], 100, d[1], 98, "stop")
        mark = IfdResult(self.a, True, d[2], 100, d[-1], 101, "open")
        trades = [Trade(self.a, d[0], 100, fill), Trade(self.a, d[1], 100, mark)]
        account = Account(300000, [(day, 299900) for day in d], trades, [(d[0], self.b, "上限")])
        result = reconcile(self.signals(), account)
        self.assertEqual(result["counts"], {"filled": 2, "skipped": 1})
        self.assertEqual(result["by_status"]["filled"]["20"]["n"], 1)
        self.assertAlmostEqual(result["net"], -100 - (100 + 98 + 100) * 100 * .0005)
        self.assertAlmostEqual(result["entries"][-1]["net"], 95)
        account.equity[-1] = (d[-1], 300000)
        with self.assertRaises(ValueError):
            reconcile(self.signals(), account)

    def test_unfilled_split_pending_and_missing_records(self):
        d = self.days
        rows = self.signals()
        daily = [(day, 300000) for day in d]
        trades = [Trade(c, s, 100, IfdResult(c, False, reason=reason))
                  for (s, c), reason in zip(rows, ("not_filled", "split", "pending"))]
        a = Account(300000, daily, trades)
        got = reconcile(rows, a)
        self.assertEqual(got["counts"], {"not_filled": 1, "pending": 1, "split": 1})
        self.assertEqual(got["net"], 0)
        for bad in (trades[:-1], trades + trades[:1],
                    [replace(trades[0], code="99990")] + trades[1:]):
            with self.assertRaises(ValueError):
                reconcile(rows, replace(a, trades=bad))
        self.records[0].picks.append(Pick(self.a, "buy"))
        with self.assertRaises(ValueError):
            self.signals()

    def test_same_records_as_weekly_and_ignore_future_prices(self):
        market = make_market(12, 190, seed=39)
        bench = market[BENCHMARK_CODE]
        start, end = bench[90].date, bench[175].date
        prior = review(market, start, end)
        result = experiment(market, start, end)
        self.assertGreater(len(result["signals"]), 0)
        for mode, report in result["paths"].items():
            weekly = prior["paths"][mode]["market"]
            self.assertAlmostEqual(report["net"], weekly["pnl"])
            self.assertEqual(report["counts"].get("filled", 0), weekly["fills"])
            self.assertEqual(sum(report["counts"].values()), len(result["signals"]))
        bench[176] = replace(bench[176], c=float("nan"))
        self.assertEqual(experiment(market, start, end), result)
