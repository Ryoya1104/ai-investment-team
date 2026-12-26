from unittest import TestCase

from paper_policy_series import sensitivity, statistics


class FeeSensitivityTest(TestCase):
    def sample(self, gaps, fee=0, status="compared", complete=True):
        return statistics([dict(left=n, right=0, ai=fee, status=status) for n in gaps], complete)

    def test_trade_and_ai_costs_reconcile_after_each_omission(self):
        base = self.sample([30, 60, 90], 20)
        high = self.sample([10, 20, 80], 20)
        row = sensitivity({5: base, 10: high}, ai=True)
        self.assertEqual(row["reversed_periods"], [1])
        self.assertFalse(row["reversed_total"])
        self.assertEqual(row["minimum_remaining"], -10)
        self.assertEqual(row["break_even_extra_ai_per_period"], 15)
        self.assertEqual(row["rates"]["10"]["total"], 50)

    def test_single_rate_is_not_a_stress_test(self):
        row = sensitivity({5: self.sample([2, 3])}, ai=False)
        self.assertIsNone(row["reversed_total"])
        self.assertIsNone(row["minimum_remaining"])
        self.assertIsNone(row["break_even_extra_ai_per_period"])

    def test_incomplete_or_identical_has_no_threshold(self):
        for other in (self.sample([10, 12], complete=False),
                      self.sample([10, 12], status="identical_fills"),
                      self.sample([10, 12], status="no_fills")):
            row = sensitivity({5: other, 10: self.sample([-5, -1])}, ai=True)
            self.assertIsNone(row["minimum_remaining"])
            self.assertIsNone(row["reversed_total"])
            self.assertIsNone(row["break_even_extra_ai_per_period"])

    def test_strict_reversal_and_nonpositive_trading_gap(self):
        row = sensitivity({5: self.sample([20, 15]), 10: self.sample([-10, 0])}, ai=True)
        self.assertTrue(row["reversed_total"])
        self.assertEqual(row["reversed_periods"], [1])
        self.assertIsNone(row["break_even_extra_ai_per_period"])
