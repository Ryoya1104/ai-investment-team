import unittest
from copy import deepcopy

from swing.backtest import BENCHMARK_CODE
from swing.synthetic import make_market
from weekly_losses import diagnose, ledger
from weekly_review import review


class WeeklyLossTest(unittest.TestCase):
    def test_fee_loss_offset_and_price_loss(self):
        weeks = {
            "a": dict(gross=2, fees=3, net=-1, by_code={"A": -5, "B": 4}),
            "b": dict(gross=-3, fees=1, net=-4, by_code={"C": -4}),
            "c": dict(gross=6, fees=1, net=5, by_code={"A": -2, "C": 7}),
        }
        for row in weeks.values():
            row.update(first="2026-01-05", last="2026-01-09", fills=0, exits=0,
                       skipped={}, unfilled=0, opportunities=[])
        result = ledger(dict(weeks=weeks, pnl=0))
        self.assertEqual(result["fee_loss_weeks"], 1)
        self.assertEqual(result["price_loss_weeks"], 1)
        self.assertEqual(result["weeks"]["c"]["losses"], {"A": -2})
        self.assertEqual(result["weeks"]["a"]["gains"], 4)
        self.assertEqual(result["weeks"]["a"]["net"], -1)
        with self.assertRaises(ValueError):
            ledger(dict(weeks=weeks, pnl=-1))

    def test_only_count_on_maturity_and_keep_outstanding_separate(self):
        first = dict(first="2025-12-25", last="2025-12-26", fills=0, exits=0,
                     net=0, gross=0, fees=0, by_code={}, skipped={"枠": 4},
                     unfilled=0, opportunities=[])
        second = dict(first, first="2025-12-29", last="2026-01-02", skipped={}, unfilled=1, opportunities=[
            dict(signal="2025-12-25", reason="枠", stock=-.01, excess=.02),
            dict(signal="2025-12-25", reason="枠", stock=.01, excess=.04),
            dict(signal="2025-12-26", reason="枠", stock=.03, excess=-.01),
            dict(signal="2025-12-26", reason="指値未成立", stock=.02, excess=.01)])
        rows = ledger(dict(weeks={"a": first, "b": second}, pnl=0))["weeks"]
        self.assertEqual(rows["a"]["pending"], {"枠": 4})
        self.assertEqual(rows["a"]["matured"], {})
        self.assertEqual(rows["b"]["pending"], {"枠": 1})
        counts = rows["b"]["matured"]["枠"]
        self.assertEqual((counts["count"], counts["days"], counts["beat_etf"],
                          counts["positive_and_beat"]), (3, 2, 2, 1))
        self.assertAlmostEqual(counts["day_mean_excess"], .01)
        with self.assertRaises(ValueError):
            ledger(dict(weeks={"b": second}, pnl=0))

    def test_each_account_reconciles_and_past_weeks_stay_fixed(self):
        market = make_market(12, 200, seed=39)
        days = [b.date for b in market[BENCHMARK_CODE]]
        start = days[90]
        raw = review(market, start, days[-1])
        original = deepcopy(raw)
        full = diagnose(market, start, days[-1])
        early = diagnose(market, start, days[155])
        for order, accounts in raw["paths"].items():
            for name, source in accounts.items():
                result = full["paths"][order][name]
                self.assertEqual(result, ledger(source))
                self.assertAlmostEqual(sum(r["net"] for r in result["weeks"].values()), source["pnl"])
                for key, row in list(early["paths"][order][name]["weeks"].items())[:-1]:
                    self.assertEqual(row, result["weeks"][key])
        self.assertEqual(original, raw)
