from copy import deepcopy
from dataclasses import replace
import unittest

import candidate_order
from dividend_replay import paired_account, simulate, verified
from swing.account import Account, Trade
from swing.backtest import BENCHMARK_CODE
from swing.paper import IfdResult
from tests.test_candidate_order import fixture


class DividendReplayTest(unittest.TestCase):
    def setUp(self):
        self.market, self.days, self.records = fixture()
        a, *_, z = self.days
        item = dict(ex_date=self.days[2], record_date=self.days[3], confirmed_on=z,
                    yen=4.5, calendar="https://example.org/dates")
        cash = {BENCHMARK_CODE: [], "11110": [item], "33330": []}
        coverage = {c: dict(state="confirmed" if rows else "none",
                            url="https://example.org/test", note="架空の確認例")
                    for c, rows in cash.items()}
        self.inputs = dict(start=a, end=z, as_of=z, source="試験", basis="unadjusted_cash",
                           payments=cash, coverage=coverage)

    def test_price_results_match_and_all_permutations_use_confirmed_amounts(self):
        before = deepcopy(self.records)
        cash = verified(self.inputs, self.days, set(self.market))
        res = simulate(self.market, self.days, self.records, cash, 3)
        orig = candidate_order.simulate(self.market, self.days, self.records, 3)
        self.assertEqual(res["exhaustive"]["price"], orig["exhaustive"])
        self.assertEqual(res["base"]["price"]["profit"], orig["accounts"]["base"]["profit"])
        self.assertEqual(res["base"]["income"], 450)
        self.assertEqual(res["exhaustive"]["total"]["losses"], 3)
        self.assertEqual(res["exhaustive"]["total"]["profit_range"], [-125, 400])
        self.assertEqual(res["received"], ["11110"])
        self.assertEqual(res["held"], ["11110", "33330"])
        self.assertEqual(self.records, before)

    def test_missing_only_from_alternative_still_stops_evaluation(self):
        payouts = verified(self.inputs, self.days, set(self.market))
        del payouts["33330"]
        with self.assertRaisesRegex(ValueError, "33330"):
            simulate(self.market, self.days, self.records, payouts, 1)

    def test_only_sales_on_ex_day_flag_order_expiry_review(self):
        payouts = verified(self.inputs, self.days, set(self.market))
        payouts["11110"][self.days[-1]] = 1
        original = simulate(self.market, self.days, self.records, payouts, 3)
        self.assertEqual(original["ex_day_review"], dict(affected=0, tested=6, exits=[]))
        prices = self.market["11110"]
        i = next(i for i, bar in enumerate(prices) if bar.date == self.days[2])
        prices[i] = replace(prices[i], l=930, al=930)
        result = simulate(self.market, self.days, self.records, payouts, 3)
        event = dict(date=self.days[2], code="11110", reason="stop")
        self.assertEqual(result["ex_day_review"], dict(affected=3, tested=6, exits=[event]))

    def test_require_evidence_of_payment_or_explicit_absence(self):
        for key, value in (("basis", "adjusted"), ("as_of", self.days[1]), ("coverage", {})):
            with self.assertRaises(ValueError):
                verified(dict(self.inputs, **{key: value}), self.days, set(self.market))
        for code, field, bad in (("11110", "state", "pending"), (BENCHMARK_CODE, "state", "confirmed"),
                                 ("33330", "url", "file:///private"), ("33330", "note", "")):
            edited = deepcopy(self.inputs)
            edited["coverage"][code][field] = bad
            with self.assertRaises(ValueError):
                verified(edited, self.days, set(self.market))
        for key, value in (("calendar", "not a source"), ("confirmed_on", "2027-01-01"),
                           ("record_date", self.days[0]), ("record_date", None)):
            edited = deepcopy(self.inputs)
            edited["payments"]["11110"][0][key] = value
            with self.assertRaises(ValueError):
                verified(edited, self.days, set(self.market))

    def test_ex_day_sale_included_purchase_excluded_and_split_rejected(self):
        days = self.days
        trade = Trade("11110", days[0], 100, IfdResult("11110", True, days[1], 100, days[2], 99, "stop"))
        account = Account(300000, [(d, 300000 if d < days[2] else 299900) for d in days], [trade])
        before = deepcopy(account)
        report = paired_account(account, {"11110": {days[1]: 10, days[2]: 1, days[3]: 5}})
        self.assertEqual(report["income"], 100)
        self.assertAlmostEqual(report["total"]["profit"], report["price"]["profit"] + 100)
        self.assertEqual(account, before)
        trade.result = replace(trade.result, reason="split")
        with self.assertRaises(ValueError):
            paired_account(account, {"11110": {}})

    def test_no_fill_is_not_a_zero_profit_observation(self):
        for row in self.records:
            row.picks = []
        result = simulate(self.market, self.days, self.records, {BENCHMARK_CODE: {}}, 1)
        self.assertEqual(result["base"], {"status": "no_fills"})
        self.assertEqual(result["exhaustive"]["total"]["status"], "no_fills")
