from dataclasses import replace
from unittest import TestCase

import paper_policy_replay as replay
import paper_policy_risk as risk


class RiskTest(TestCase):
    def setUp(self):
        self.samples = list(replay.demo())

    def result(self):
        report = replay.compare(self.samples)
        result = risk.analyze(report, self.samples)
        self.assertEqual(report, replay.compare(self.samples))
        return result["accounts"]["value"]["lead"]

    def test_close_at_gap_is_charged_to_decision_week(self):
        data = self.result()
        trade = data["orders"][0]
        self.assertEqual(trade["carried_stop"], 94)
        self.assertEqual(trade["shortfall_yen"], 599.7)
        self.assertEqual(trade["net"], -1209.4)
        self.assertEqual(trade["risk_budget_yen"], 6000)
        self.assertFalse(trade["over_budget"])
        self.assertEqual(data["weeks"]["2026-W10"]["shortfall_yen"], 599.7)
        self.assertEqual(data["weeks"]["2026-W11"]["shortfall_yen"], 0)
        self.assertEqual(data["total"]["at_stop_net"], -609.7)
        self.assertEqual(data["total"]["pending"], 1)
        self.assertEqual(data["total"]["unfilled"], 1)

    def test_policy_and_ai_differences_balance(self):
        result = risk.analyze(replay.compare(self.samples), self.samples)
        self.assertEqual(result["primary"]["shortfall_delta"], 0)
        self.assertEqual(result["secondary"]["value"]["single"],
                         dict(net_delta=-1209.4, at_stop_delta=-609.7, shortfall_delta=599.7))

    def test_crash_and_smaller_budget_for_following_signal(self):
        for sample in self.samples[2:]:
            bars = sample[2]["33330"]
            bars[2] = replace(bars[2], o=25, l=22)
        data = self.result()
        first, second = data["orders"][:2]
        self.assertTrue(first["over_budget"])
        self.assertEqual(first["net"], -7506.25)
        self.assertEqual(data["total"]["excess_yen"], 1506.25)
        self.assertAlmostEqual(second["risk_budget_yen"], 5849.875)
        self.assertIsNone(second["over_budget"])
        self.assertEqual(data["total"]["over_budget"], 1)

    def test_marked_and_pending_are_not_sales(self):
        self.samples = self.samples[:2]
        data = self.result()
        self.assertEqual(data["total"]["net"], 295)
        self.assertEqual(data["total"]["closed"], 0)
        self.assertEqual(data["total"]["at_stop_net"], 295)
        self.assertIsNone(data["orders"][0]["over_budget"])
        self.samples.pop()
        self.assertIsNone(self.result()["orders"][0]["net"])

    def test_open_below_initial_stop_is_not_a_gap_sale(self):
        self.samples = self.samples[:2]
        bars = self.samples[-1][2]["33330"]
        bars[1] = replace(bars[1], o=88, l=85)
        data = self.result()
        self.assertEqual(data["total"]["gaps"], 0)
        self.assertEqual(data["total"]["gap_cancelled"], 1)
        self.assertEqual(data["total"]["net"], 0)

    def test_changed_records_rejected(self):
        report = replay.compare(self.samples)
        report["accounts"]["switch"]["lead"]["orders"][0]["sell"] += 1
        with self.assertRaises(ValueError):
            risk.analyze(report, self.samples)
