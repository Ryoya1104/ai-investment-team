from unittest import TestCase

import paper_policy_series as series


def trade(amount, **extra):
    item = dict(added_profit=0, avoided_loss=0, added_loss=0, missed_profit=0, open_delta=0,
                pending=0, unfilled=0, gap_cancelled=0)
    item.update(extra)
    return dict(item, net=amount, fee_delta=0, gross=amount)


class WeekTest(TestCase):
    def test_split_week_combined_before_removal_and_ai_cost_stays(self):
        periods = [{"2024-W34": trade(-4, added_loss=-4), "2024-W35": trade(20, added_profit=20)},
                   {"2024-W35": trade(-12, missed_profit=-12), "2024-W36": trade(10, avoided_loss=10)}]
        total = dict(total=8, ai_difference=6, comparable=True, deltas=[13, -5])
        summary = series.weekly_contributions(periods, total, [3, 3])
        self.assertEqual(summary["best_weeks"], ["2024-W36"])
        self.assertEqual(summary["without_best"], -2)
        self.assertEqual(summary["weeks"]["2024-W35"]["net"], 8)
        self.assertEqual(summary["weeks"]["2024-W35"]["periods"], 2)
        self.assertEqual(summary["weeks"]["2024-W35"]["missed_profit"], -12)
        self.assertIsNone(series.weekly_contributions(periods, dict(total, comparable=False), [3, 3])["without_best"])

    def test_ties_remove_only_one_and_no_positive_week(self):
        periods = [{"2025-W52": trade(7, open_delta=7)}, {"2026-W01": trade(7, added_profit=7)}]
        total = dict(total=14, ai_difference=0, comparable=True, deltas=[7, 7])
        result = series.weekly_contributions(periods, total, [0, 0])
        self.assertEqual(result["best_weeks"], ["2025-W52", "2026-W01"])
        self.assertEqual(result["without_best"], 7)
        periods = [{"2025-W52": trade(0, pending=1)}, {"2026-W01": trade(-1, added_loss=-1)}]
        result = series.weekly_contributions(periods, dict(total, total=-1, deltas=[0, -1]), [0, 0])
        self.assertEqual(result["best_weeks"], [])
        self.assertIsNone(result["without_best"])

    def test_calendar_buckets_and_invalid_totals(self):
        row = dict(net=4, gross=4, fee_delta=0, direct=trade(6, avoided_loss=6), replacement=trade(-3, added_loss=-3),
                   later=trade(1, open_delta=1, unfilled=1))
        periods = [{"2024-W35": row}]
        total = dict(total=4, ai_difference=0, comparable=True, deltas=[4])
        result = series.weekly_contributions(periods, total, [0])
        week = result["weeks"]["2024-W35"]
        self.assertEqual((week["direct"], week["replacement"], week["later"]), (6, -3, 1))
        self.assertEqual(week["unfilled"], 1)
        self.assertIsNone(result["without_best"])
        with self.assertRaises(ValueError):
            series.weekly_contributions(periods, dict(total, deltas=[3]), [0])
        row["later"]["open_delta"] = 2
        with self.assertRaises(ValueError):
            series.weekly_contributions(periods, total, [0])
