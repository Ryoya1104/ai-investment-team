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
                "2024-W34": dict(remaining=14, later_orders=[]), "2024-W35": dict(remaining=-6, later_orders=["2024-09-02"]),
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

    def test_tied_negative_weeks_and_losses_hidden_by_positive_contributions(self):
        base = self.weeks["weeks"]["2024-W34"]
        self.weeks["weeks"]["2024-W35"] = dict(base, net=8, missed_profit=-3, avoided_loss=15)
        self.weeks["weeks"]["2024-W36"] = dict(base)
        self.weeks["weeks"]["2024-W37"] = dict(base, net=14, added_loss=0, added_profit=14)
        self.weeks.update(best_weeks=["2024-W37"], without_best=-6, gross=18, fee_delta=4)
        self.weeks["replay"]["weeks"]["2024-W37"] = dict(remaining=8, later_orders=[])
        self.weeks["replay"]["weeks"]["2024-W34"].update(path_delta=2, later_orders=["2024-08-28"])
        self.weeks["replay"]["weeks"]["2024-W35"].update(path_delta=-6)
        self.weeks["replay"]["weeks"]["2024-W36"].update(remaining=12, path_delta=0)
        text = self.render()
        self.assertEqual(text.count("差額が最も小さい判断週"), 2)
        self.assertIn("2024-W35　+8.00円", text)
        self.assertIn("見送り利益 -3.00円", text)
        self.assertIn("単純控除 +12.00円　再生後 +14.00円", text)
        self.assertIn("後続注文変更 2024-08-28", text)
        self.totals["comparable"] = False
        held = self.render()
        self.assertIn("見送り利益 -3.00円", held)
        self.assertIn("比較保留", held)
        self.assertNotIn("再生後", held)

    def test_selected_period_fee_can_erase_trading_improvement_and_hold_no_fills(self):
        from paper_policy_summary import ai_cost_lines
        tests = [dict(policy=p) for p in ("switch", "value")]
        rates = {"5": dict(deltas=[20, -70], statuses=["compared", "identical_fills"], total=-50, ai_difference=140),
                 "10": dict(deltas=[-10, -60], statuses=["compared", "no_fills"], total=-70, ai_difference=140)}
        text = "\n".join(ai_cost_lines("分析単独", tests, rates, 70))
        self.assertIn("第2期 相場切替 10bp", text)
        self.assertIn("控除前 +60.00円 → 控除後 -10.00円", text)
        self.assertIn("期間AI費差でマイナスに転換", text)
        self.assertIn("同一約定", text)
        self.assertIn("無約定あり", text)
        self.assertNotIn("第1期", text)
        self.assertEqual(text.count("マイナスに転換"), 1)
        with self.assertRaises(ValueError):
            ai_cost_lines("分析単独", tests, rates, 100)
        rates["5"]["deltas"] = [20]
        with self.assertRaises(ValueError):
            ai_cost_lines("分析単独", tests, rates, 70)
