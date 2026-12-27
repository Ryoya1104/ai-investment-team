from unittest import TestCase

from paper_policy_summary import comparison_lines


class SummaryTest(TestCase):
    def setUp(self):
        self.totals = dict(total=8, deltas=[13, -5], positive=1, negative=1, tied=0, ai_difference=6,
                           statuses=["compared", "compared"], comparable=True, minimum_remaining=-5)
        self.weeks = dict(gross=15, fee_delta=1, without_best=-2, best_weeks=["2024-W36"], weeks={
            "2024-W34": dict(net=-4, fee_delta=1, added_loss=-4, added_profit=0, avoided_loss=0, missed_profit=0, open_delta=0),
            "2024-W35": dict(net=8), "2024-W36": dict(net=10)},
            replay=dict(reversed=["2024-W35"], minimum_remaining=-6, weeks={
                "2024-W34": dict(remaining=14), "2024-W35": dict(remaining=-6, later_orders=["2024-09-02"]),
                "2024-W36": dict(remaining=7, later_orders=[])}))

    def render(self):
        return "\n".join(comparison_lines("3役−分析単独", self.totals, self.weeks))

    def test_week_of_largest_attribution_can_differ_from_sign_change(self):
        text = self.render()
        self.assertIn("2024-W34", text)
        self.assertIn("2024-W35", text)
        self.assertIn("2024-W36", text)
        self.assertIn("-6.00円", text)
        self.assertIn("-2.00円", text)
        self.assertIn("+8.00円", text)
        self.assertIn("後続注文変更1日", text)

    def test_no_verdict_on_missing_coverage_or_same_fills(self):
        self.totals.update(comparable=False, statuses=["no_fills", "identical_fills"])
        text = self.render()
        self.assertIn("無約定", text)
        self.assertIn("同一約定", text)
        self.assertNotIn("反転", text)
        self.assertNotIn("最小", text)
        self.totals["statuses"] = ["compared", "compared"]
        self.assertIn("記録", self.render())

    def test_no_positive_weeks_or_negative_weeks(self):
        self.weeks.update(without_best=None, best_weeks=[], weeks={"2026-W01": dict(net=0)})
        self.weeks["replay"].update(weeks={"2026-W01": dict(remaining=0)}, reversed=[], minimum_remaining=0)
        self.totals.update(total=0, positive=0, negative=0, tied=2, minimum_remaining=0)
        text = self.render()
        self.assertNotIn("None", text)
        self.assertNotIn("2024-", text)
        self.assertIn("反転なし", text)
