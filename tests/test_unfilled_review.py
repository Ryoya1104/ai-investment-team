from dataclasses import replace
import unittest

import signal_outcomes
from swing.account import Account, Trade
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.paper import DayRecord, IfdResult, Pick
from swing.sizing import SizingParams
from swing.synthetic import business_dates, make_market
from unfilled_review import diagnose, experiment, inspect_one


class UnfilledTest(unittest.TestCase):
    def setUp(self):
        self.params = SizingParams()
        self.code = "11110"
        self.days = business_dates("2026-02-02", 6)
        self.pick = Pick(self.code, "buy", 1000, 950, 60, 100)
        self.bars = [Bar(d, self.code, 1010, 1030, 1005, 1020, 100, 102000,
                         1010, 1030, 1005, 1020, 100) for d in self.days]

    def one(self, **values):
        return inspect_one(self.pick, self.bars[0], replace(self.bars[1], **values), self.params)

    def test_original_stop_and_inclusive_threshold(self):
        self.assertEqual(self.one()["status"], "within")
        self.assertEqual(self.one()["lot_risk"], 6000)
        moved = self.one(o=1010.1)
        self.assertEqual((moved["status"], moved["over_cash"], moved["over_risk"]), ("outside", False, True))
        self.assertEqual(moved["lot_risk"], 6010)
        self.pick = replace(self.pick, limit=3000, stop=2990)
        over = self.one(o=3001, h=3012, l=3001, c=3006)
        self.assertTrue(over["over_cash"])
        self.assertFalse(over["over_risk"])

    def test_locked_or_inconsistent(self):
        result = self.one(h=1040, o=1040, l=1040, c=1040)
        self.assertEqual(result, dict(cause="locked_up", status="not_assessed"))
        for changes in (dict(l=1000), dict(factor=0.5), dict(code="10000"), dict(date=self.days[0])):
            with self.assertRaises(ValueError):
                self.one(**changes)

    def test_only_expired_unfilled_with_known_fifth_day(self):
        data = {self.code: self.bars, BENCHMARK_CODE: [replace(r, code=BENCHMARK_CODE) for r in self.bars]}
        records = [DayRecord(day, picks=[self.pick]) for day in self.days]
        refs = signal_outcomes.references(data, self.days, records)
        trades = [Trade(self.code, day, 100, IfdResult(self.code, False, reason=reason))
                  for day, reason in zip(self.days, ["not_filled", "not_filled", "split"])]
        trades.append(Trade(self.code, self.days[-1], 100, IfdResult(self.code, False, reason="pending")))
        acct = Account(300000, [(d, 300000) for d in self.days], trades,
                       [(day, self.code, "現金が足りない") for day in self.days[3:5]])
        result = diagnose(data, self.days, records, acct, refs, self.params)
        self.assertEqual(result["counts"], dict(not_filled=2, pending=1, split=1, skipped=2))
        self.assertEqual(len(result["rows"]), 2)
        self.assertEqual(result["rows"][0]["evaluated"], self.days[1])
        self.assertEqual((result["all"]["n"], result["all"]["pending"]), (1, 1))
        self.assertNotIn("5", result["rows"][1]["windows"])
        self.assertEqual(result["net"], 0)
        self.assertIsNone(result["groups"]["outside"]["per_signal"]["stock"])
        trades[-1] = replace(trades[-1], result=replace(trades[-1].result, reason="not_filled"))
        with self.assertRaises(ValueError):
            diagnose(data, self.days, records, acct, refs, self.params)

    def test_same_as_original_reconciliation_and_ignores_future_bars(self):
        market = make_market(n_days=250)
        start, end = (market[BENCHMARK_CODE][k].date for k in (90, 239))
        prior = signal_outcomes.experiment(market, start, end)
        result = experiment(market, start, end)
        for order, view in result["paths"].items():
            source = prior["paths"][order]
            self.assertEqual(view["net"], source["net"])
            self.assertEqual(view["counts"], source["counts"])
            self.assertGreater(len(view["rows"]), 0)
            self.assertEqual(len(view["rows"]), source["counts"]["not_filled"])
            self.assertEqual(view["all"]["n"], source["by_status"]["not_filled"]["5"]["n"])
        self.assertEqual(result, experiment({k: v[:240] for k, v in market.items()}, start, end))
