from copy import deepcopy
from unittest import TestCase

from paper_policy_reversion import combine


def row(total, attributed, effect, day):
    return dict(attributed=attributed, effect=effect, remaining=total-effect,
                changed_orders=[day], later_orders=[], changed_fills=[])


class ReversionTest(TestCase):
    def setUp(self):
        self.results = [
            dict(total=13, weeks={"2024-W34": row(13, -4, -6, "2024-08-21"),
                                  "2024-W35": row(13, 20, 18, "2024-08-27")}),
            dict(total=-5, weeks={"2024-W35": row(-5, -12, -4, "2024-08-29"),
                                  "2024-W36": row(-5, 10, 1, "2024-09-02")})]
        self.results[1]["weeks"]["2024-W35"]["later_orders"] = ["2024-09-02"]
        self.totals = dict(total=8, comparable=True, deltas=[13, -5])
        self.weeks = {"2024-W34": dict(net=-4, periods=1), "2024-W35": dict(net=8, periods=2),
                      "2024-W36": dict(net=10, periods=1)}

    def test_split_week_only_switches_parts_of_the_same_week(self):
        original = deepcopy(self.results)
        summary = combine(self.results, self.totals, self.weeks)
        middle = summary["weeks"]["2024-W35"]
        self.assertEqual(middle["effect"], 14)
        self.assertEqual(middle["remaining"], -6)
        self.assertEqual(middle["path_delta"], -6)
        self.assertEqual(middle["changed_orders"], ["2024-08-27", "2024-08-29"])
        self.assertEqual(middle["later_orders"], ["2024-09-02"])
        self.assertEqual(summary["weeks"]["2024-W34"]["remaining"], 14)
        self.assertEqual(summary["weeks"]["2024-W36"]["remaining"], 7)
        self.assertEqual(summary["minimum_remaining"], -6)
        self.assertEqual(summary["reversed"], ["2024-W35"])
        self.assertEqual(self.results, original)

    def test_zero_is_not_reversal_and_limited_suppresses_verdict(self):
        self.results[0]["weeks"]["2024-W35"].update(effect=12, remaining=1)
        summary = combine(self.results, self.totals, self.weeks)
        self.assertEqual(summary["minimum_remaining"], 0)
        self.assertEqual(summary["reversed"], [])
        self.totals["comparable"] = False
        summary = combine(self.results, self.totals, self.weeks)
        self.assertIsNone(summary["minimum_remaining"])
        self.assertIsNone(summary["reversed"])
        self.assertEqual(summary["weeks"]["2024-W35"]["remaining"], 0)

    def test_missing_or_mismatched_week_is_rejected(self):
        with self.assertRaises(ValueError):
            combine(self.results[:1], self.totals, self.weeks)
        entry = self.results[1]["weeks"]["2024-W35"]
        for field in ("remaining", "effect", "attributed"):
            entry[field] += 1
            with self.assertRaises(ValueError):
                combine(self.results, self.totals, self.weeks)
            entry[field] -= 1
        del self.results[1]["weeks"]["2024-W35"]
        with self.assertRaises(ValueError):
            combine(self.results, self.totals, self.weeks)
