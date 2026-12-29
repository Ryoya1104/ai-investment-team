from dataclasses import replace
from unittest import TestCase

import paper_policy_ai as ai


class WeeklyAITest(TestCase):
    def setUp(self):
        self.samples = list(ai.replay.demo())

    def report(self, arm="single", policy="value"):
        return ai.analyze(ai.replay.compare(self.samples))["policies"][policy][arm]

    def test_extra_loss_first_week_and_pending_last_week(self):
        result = self.report()
        self.assertEqual(result["weeks"]["2026-W10"]["added_loss"], -1209.4)
        self.assertEqual(result["weeks"]["2026-W11"]["pending"], 1)
        self.assertEqual(result["weeks"]["2026-W11"]["unfilled"], 1)
        self.assertEqual(result["total"]["net"], -1209.4)
        self.assertEqual(result["total"]["by_context"]["free"]["net"], -1209.4)
        common = self.report("rule")
        self.assertEqual(common["total"]["common"], 3)
        self.assertEqual(common["total"]["net"], 0)

    def test_avoided_loss_and_later_capacity(self):
        self.samples[0][4]["S01"]["統括"]["評価"] = "見送り"
        self.samples[1][3]["S01"]["screen"].update(limit=98, stop=86, width=10)
        result = self.report("rule")
        self.assertEqual(result["total"]["avoided_loss"], 1209.4)
        self.assertEqual(result["total"]["added_loss"], -208.7)
        self.assertEqual(result["total"]["by_context"]["holding"]["net"], -208.7)
        self.assertAlmostEqual(result["total"]["net"], 1000.7)

    def test_missed_profit_and_open_mark(self):
        self.samples[0][4]["S01"]["統括"]["評価"] = "見送り"
        self.samples = self.samples[:2]
        total = self.report("rule")["total"]
        self.assertEqual(total["open_delta"], -295)
        self.assertEqual(total["missed_profit"], 0)
        self.samples = list(ai.replay.demo())[:3]
        self.samples[0][4]["S01"]["統括"]["評価"] = "見送り"
        bars = self.samples[2][2]["33330"]
        bars[-1] = replace(bars[-1], o=106, h=121, l=100, c=110)
        total = self.report("rule")["total"]
        self.assertEqual(total["missed_profit"], -1089.45)
        self.assertEqual(total["open_delta"], 694.85)
        self.assertEqual(total["net"], -394.6)

    def test_added_profit_and_gap_cancellation(self):
        self.samples = self.samples[:3]
        bars = self.samples[2][2]["33330"]
        bars[-1] = replace(bars[-1], o=106, h=121, l=100, c=110)
        self.assertEqual(self.report()["total"]["added_profit"], 1089.45)
        self.samples = list(ai.replay.demo())[:2]
        bars = self.samples[1][2]["33330"]
        bars[-1] = replace(bars[-1], o=90, l=88)
        total = self.report()["total"]
        self.assertEqual(total["gap_cancelled"], 1)
        self.assertEqual(total["net"], 0)

    def test_funding_and_unexplained_order_difference(self):
        source = ai.replay.compare(self.samples)
        group = source["accounts"]["value"]
        group["single"]["days"][0]["cash"] = 100
        row = ai.analyze(source)["policies"]["value"]["single"]
        self.assertEqual(row["total"]["by_context"]["funding"]["net"], -1209.4)
        group["lead"]["days"][0]["next"] = None
        group["lead"]["orders"][0]["signal"] = "2020-01-01"
        with self.assertRaises(ValueError):
            ai.analyze(source)

    def test_missing_review_and_empty_weeks(self):
        self.samples[0] = (*self.samples[0][:4], None, False)
        total = self.report("rule")["total"]
        self.assertEqual(total["by_context"]["missing_answers"]["net"], 1209.4)
        self.assertEqual(len(self.report()["weeks"]), 2)

    def test_different_orders_same_date_and_wrong_overlap(self):
        day, _, market, firms, answers, _ = self.samples[0]
        firms["S02"] = dict(firms["S01"], code="44440")
        answers["S02"] = {"分析":{"評価":"候補"}, "統括":{"評価":"見送り"}}
        for _, _, market, *_ in self.samples:
            market["44440"] = [replace(b, code="44440") for b in market["33330"]]
        total = self.report()["total"]
        self.assertEqual(total["by_context"]["other_order"]["count"], 2)
        self.assertEqual(total["net"], 0)
        source = ai.replay.compare(self.samples)
        bad = source["accounts"]["value"]["rule"]
        bad["orders"][0]["pnl"] += 1
        bad["net"] += 1
        with self.assertRaises(ValueError):
            ai.analyze(source)

    def test_offsetting_orders_and_pending_do_not_disappear_from_context(self):
        row = ai.summarize([("lead_only", "closed", -30, "other_order"),
                            ("control_only", "closed", -30, "other_order"),
                            ("common", "unfilled", None, None),
                            ("lead_only", "pending", None, "free")])
        group = row["by_context"]["other_order"]
        self.assertEqual(group["net"], 0)
        self.assertEqual(group["added_loss"], -30)
        self.assertEqual(group["avoided_loss"], 30)
        self.assertEqual(group["lead_only"], 1)
        self.assertEqual(group["control_only"], 1)
        self.assertEqual(row["by_context"]["free"]["pending"], 1)
        self.assertNotIn(None, row["by_context"])
