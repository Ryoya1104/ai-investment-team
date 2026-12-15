import unittest

from earnings_control import compare, incomes
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.synthetic import business_dates
from tests.test_earnings_audit import event


class EarningsControlTest(unittest.TestCase):
    def setUp(self):
        days = business_dates("2026-01-05", 40)
        self.day = days[10]
        self.market = {c: [Bar(d, c, 990, 1000, 980, 990, 100000, 99000000,
                              990, 1000, 980, 990, 100000) for d in days]
                       for c in (BENCHMARK_CODE, "11110", "22220")}
        self.a = ("1111", self.day)
        self.b = ("2222", self.day)
        self.report = dict(date=days[-1], rows=[event(*self.a, -0.2, False), event(*self.b, 0.1, True)])

    def test_evidence(self):
        e = dict(code="1111", release=self.day, source="test")
        spec = dict(fingerprint="id", batch=dict(events=[e]))
        item = dict(e, parent_million=1)
        self.assertEqual(incomes(spec, dict(fingerprint="id", events=[item])), {self.a: 1})
        for rows in ([], [item, item], [dict(item, source="other")], [dict(item, code="2222")],
                     [dict(item, parent_million=True)], [e], [dict(item, parent_million=0.5)]):
            with self.assertRaises(ValueError):
                incomes(spec, dict(fingerprint="id", events=rows))
        with self.assertRaises(ValueError):
            incomes(spec, dict(fingerprint="other", events=[item]))

    def test_denominator_and_no_mutation(self):
        for loss in (-1, 0):
            result = compare(self.report, self.market, {self.a: loss, self.b: 1})
            self.assertEqual(result["returns"]["20"]["positive"], 0.05)
            for row in result["accounts"].values():
                self.assertTrue(row["same_fills"])
                self.assertEqual(row["text_minus_positive_yen"], 0)
        self.assertFalse(self.report["rows"][0]["kept"])

    def test_equal_profits_different_fills(self):
        result = compare(self.report, self.market, {self.a: 1, self.b: 0})
        self.assertAlmostEqual(result["returns"]["5"]["text_minus_positive"], 0.15)
        row = result["accounts"]["low_first"]
        self.assertFalse(row["same_fills"])
        self.assertEqual(row["text_minus_positive_yen"], 0)

    def test_no_fills_and_no_candidates(self):
        self.report["rows"][0]["numeric"] = False
        result = compare(self.report, self.market, {self.a: 1, self.b: 0})
        self.assertEqual(result["positive"], 0)
        self.assertIsNone(result["accounts"]["high_first"]["text_minus_positive_yen"])
        self.report["rows"][1]["numeric"] = False
        self.assertFalse(compare(self.report, self.market, {})["returns"])
