from unittest import TestCase

import paper_policy_weeks as weeks
import paper_policy_replay as replay


class WeekTest(TestCase):
    def setUp(self):
        self.samples = list(replay.demo())

    def report(self, arm="single"):
        report = replay.compare(self.samples)
        result = weeks.analyze(report, self.samples)
        self.assertEqual(replay.compare(self.samples), report)
        return result["policies"]["value"][arm]

    def test_cross_week_exit_and_pending(self):
        pair = self.report()
        first, second = pair["weeks"].values()
        self.assertEqual(first["marked_gap"], 0)
        self.assertEqual(first["lead_effect"], -1209.4)
        self.assertEqual(first["remaining"], 0)
        self.assertEqual(first["changed_fills"], [self.samples[1][0]])
        self.assertEqual(second["lead_effect"], 0)
        self.assertEqual(second["marked_gap"], -1209.4)
        self.assertFalse(second["pending"])
        self.assertEqual(pair["status"], "no_fills")
        self.assertIsNone(pair["min_remaining"])

    def test_later_order_uses_freed_slot(self):
        # 最初の金曜だけを分析単独にすると月曜に枠が空く。
        self.samples[1][3]["S01"]["screen"].update(limit=98, stop=86, width=10)
        row = self.report()["weeks"]["2026-W10"]
        self.assertEqual(row["later_orders"], [self.samples[1][0]])
        self.assertEqual(row["lead_effect"], -1000.7)
        self.assertEqual(row["remaining"], -208.7)
        self.assertEqual(row["changed_fills"], [self.samples[1][0], self.samples[2][0]])

    def test_two_distinct_fills_and_incomplete_coverage(self):
        self.samples[0][4]["S01"]["分析"]["評価"] = "候補"
        self.samples[0][4]["S01"]["統括"]["評価"] = "見送り"
        self.samples[1][3]["S01"]["screen"].update(limit=98, stop=86, width=10)
        pair = self.report()
        self.assertEqual(pair["status"], "compared")
        self.assertEqual(pair["delta"], 1000.7)
        self.assertEqual(pair["min_remaining"], 0)
        self.samples[-1] = (*self.samples[-1][:4], None, False)
        self.assertIsNone(self.report()["min_remaining"])

    def test_unreviewed_rule_and_shared_orders(self):
        pair = self.report("rule")
        self.assertEqual(pair["status"], "identical_fills")
        self.assertEqual(pair["delta"], 0)
        self.samples[0] = (*self.samples[0][:4], None, False)
        pair = self.report("rule")
        self.assertEqual(pair["weeks"]["2026-W10"]["remaining"], 0)
        self.assertIsNone(pair["min_remaining"])

    def test_open_mark_and_tamper(self):
        self.samples = self.samples[:2]
        self.assertEqual(self.report()["weeks"]["2026-W10"]["lead_effect"], 295)
        report = replay.compare(self.samples)
        report["accounts"]["value"]["single"]["net"] += 10
        with self.assertRaises(ValueError):
            weeks.analyze(report, self.samples)
