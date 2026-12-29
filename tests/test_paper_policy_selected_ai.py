from unittest import TestCase

from paper_policy_series import selected_ai


def accounts(lead, single, rule):
    rows = dict(lead=dict(net_yen=lead, ai_yen=10), single=dict(net_yen=single, ai_yen=5),
                rule=dict(net_yen=rule, ai_yen=0))
    pairs = {k: dict(status="compared", net_gap_yen=lead-r["net_yen"], ai_gap_yen=10-r["ai_yen"])
             for k, r in rows.items() if k != "lead"}
    return rows, pairs


def saved(value, switch):
    group = dict(accounts=dict(value=value[0], switch=switch[0]),
                 secondary=dict(value=value[1], switch=switch[1]))
    return dict(report=dict(rates={"10": dict(filtered=group)}))


class SelectedAITest(TestCase):
    def test_match_each_policy_and_exclude_training(self):
        other = accounts(999, 0, 0)
        results = [saved(other, other), saved(other, accounts(5, -2, -4)), saved(accounts(-6, -1, 6), other)]
        choices = [dict(policy="switch", net_yen=5), dict(policy="value", net_yen=-6)]
        ai = selected_ai(choices, results, 10)
        self.assertEqual(ai["single"]["deltas"], [7, -5])
        self.assertEqual(ai["single"]["ai_difference"], 10)
        self.assertEqual(ai["rule"]["total"], -3)
        self.assertEqual(ai["rule"]["minimum_remaining"], -12)
        choices[0]["net_yen"] += 1
        with self.assertRaises(ValueError):
            selected_ai(choices, results, 10)

    def test_one_test_period_cannot_be_left_out(self):
        trial = accounts(3, 1, 2)
        single = selected_ai([dict(policy="value", net_yen=3)], [{}, saved(trial, trial)], 10)["single"]
        self.assertTrue(single["comparable"])
        self.assertIsNone(single["minimum_remaining"])
        self.assertEqual(single["without_each"], [])

    def test_contexts_merge_across_period_boundary_and_check_both_sides(self):
        from paper_policy_ai import summarize
        from paper_policy_series import merge_contexts

        first = summarize([("lead_only", "closed", -5, "other_order")])
        second = summarize([("control_only", "closed", 6, "other_order"),
                            ("lead_only", "open", 3, "free")])
        items = [{"weeks": {"week": r}} for r in (first, second)]
        rows = {"weeks": {"week": dict(net=-8, added_loss=-5, missed_profit=-6,
                                       added_profit=0, avoided_loss=0, open_delta=3)}}
        merge_contexts(rows, items)
        self.assertEqual(rows["by_context"], rows["weeks"]["week"]["by_context"])
        self.assertEqual(rows["by_context"]["other_order"]["count"], 2)
        self.assertEqual(rows["by_context"]["other_order"]["net"], -11)
        first["lead_only"] = 0
        with self.assertRaises(ValueError):
            merge_contexts(rows, items)
