import unittest
from copy import deepcopy
from dataclasses import replace

from exit_review import inspect_account, simulate, summarize
from swing.account import Account, Trade
from swing.paper import IfdResult
from swing.synthetic import business_dates
from tests.test_candidate_order import fixture


class ExitReviewTest(unittest.TestCase):
    def setUp(self):
        self.days = business_dates("2025-01-06", 36)
        self.index = {d: i for i, d in enumerate(self.days)}
        self.code = "11110"
        self.closes = {self.code: {d: 102 for d in self.days}}
        self.cash = {self.code: {}}

    def account(self, last, reason="stop"):
        result = IfdResult(self.code, True, self.days[1], 100, self.days[last], 106, reason)
        trade = Trade(self.code, self.days[0], 100, result)
        return Account(300000, [(d, 300000 + (600 if i >= last else 0)) for i, d in enumerate(self.days)], [trade])

    def check(self, account, window=30):
        return inspect_account(account, self.days, self.index, self.closes, self.cash, window)

    def test_expiry_is_after_the_last_included_day(self):
        self.assertFalse(self.check(self.account(30))["reviews"])
        a = self.account(31)
        self.assertFalse(self.check(a, 31)["reviews"])
        item, = self.check(a)["reviews"]
        self.assertEqual((item["time_limit"], item["previous"]), (self.days[31], self.days[30]))
        self.assertEqual(item["sessions"], 31)
        self.assertAlmostEqual(item["earlier"], 195)
        self.assertAlmostEqual(item["later"], 394.7)

    def test_ex_day_fill_and_later_ex_day_sale(self):
        self.cash[self.code] = {self.days[1]: 90, self.days[5]: 2, self.days[9]: 3}
        self.assertFalse(self.check(self.account(4))["reviews"])
        item, = self.check(self.account(5, "gap"))["reviews"]
        self.assertEqual(item["ex_dates"], [self.days[5]])
        self.assertEqual(item["review_from"], self.days[5])
        self.assertAlmostEqual(item["income"], 200)
        self.assertAlmostEqual(item["net"], 789.7)
        self.assertAlmostEqual(item["later"], 594.7)

    def test_overlap_uses_earliest_boundary_once_and_does_not_sell_open_holdings(self):
        self.cash[self.code] = {self.days[2]: 2, self.days[31]: 3}
        a = self.account(35, "open")
        before = deepcopy(a)
        path = self.check(a)
        self.assertEqual(a, before)
        item, = path["reviews"]
        self.assertEqual(item["review_from"], self.days[2])
        self.assertAlmostEqual(item["net"], 1095)
        self.assertEqual(item["income"], 500)
        self.assertEqual((item["previous"], item["time_limit"]), (self.days[1], self.days[31]))
        result = summarize([path, path])
        self.assertEqual((result["affected"], result["exits"], result["marked"]), (2, 0, 2))
        self.assertEqual(result["events"][0]["paths"], 2)
        self.cash[self.code] = {self.days[33]: 1}
        self.assertEqual(self.check(a)["reviews"][0]["review_from"], self.days[31])

    def test_invalid_or_incomplete_ledger(self):
        with self.assertRaisesRegex(ValueError, "一致"):
            self.check(self.account(4, "open"))
        with self.assertRaisesRegex(ValueError, "分割"):
            self.check(self.account(4, "split"))
        with self.assertRaises(ValueError):
            self.check(self.account(3), True)
        a = self.account(4)
        a.equity[-1] = self.days[-1], 300900
        with self.assertRaisesRegex(ValueError, "口座"):
            self.check(a)
        self.assertEqual(summarize([dict(fills=0)]), dict(status="no_fills", missing=1))

    def test_replay_checks_both_windows_and_uncovered_fills(self):
        data, days, records = fixture()
        data[self.code][23] = replace(data[self.code][23], l=900, al=900)
        cash = {self.code: {days[2]: 2}, "33330": {}}
        result = simulate(data, days, records, cash, 3)
        a, b = (result["windows"][n] for n in ("30", "31"))
        self.assertEqual(a, b)
        self.assertEqual(a["exits"], 3)
        self.assertEqual(a["events"][0]["review_from"], days[2])
        self.assertAlmostEqual(a["means"]["net"], sum(a["means"][k] for k in ("other", "earlier", "later")))
        self.assertEqual(result, simulate(data, days, records, cash, 3))
        with self.assertRaisesRegex(ValueError, "11110"):
            simulate(data, days, records, {}, 1)
        with self.assertRaises(ValueError):
            simulate(data, days, records, cash, 0)
