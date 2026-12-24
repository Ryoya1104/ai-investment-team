from copy import deepcopy
from dataclasses import replace
from unittest import TestCase

import paper_policy_impacts as impacts
import paper_policy_replay as replay
import paper_policy_scenarios as scenarios
from swing.synthetic import business_dates


class ImpactTest(TestCase):
    def setUp(self):
        self.samples = list(replay.demo())
        self.days = business_dates(self.samples[0][0], 12)
        for sample in self.samples:
            sample[3]["S01"]["schedule"] = self.days[-1]
        self.samples[0][3]["S01"]["schedule"] = self.days[5]

    def inspect(self):
        report = replay.compare(self.samples)
        expected = scenarios.analyze(report, self.samples, self.days, 10, 30, 100)
        return impacts.analyze(report, self.samples, self.days, expected)["value"]

    def test_friday_signal_and_following_week_loss_are_not_double_counted(self):
        group = self.inspect()
        first, second = group["effect"]["lead"]["weeks"].values()
        self.assertEqual(first["direct"]["avoided_loss"], 1218.8)
        self.assertEqual(first["net"], 1218.8)
        self.assertEqual(second["net"], 0)
        self.assertEqual(second["later"]["gap_cancelled"], 1)
        gap = group["original"]["single"]
        self.assertEqual(gap["trading_yen"], -1218.8)
        self.assertEqual(gap["net_yen"], -1288.8)
        self.assertEqual(group["filtered"]["single"]["net_yen"], -70)
        self.assertFalse(gap["comparable"])

    def test_missed_gain_and_replacement_cancel_each_other(self):
        self.samples = self.samples[:3]
        _, _, _, firms, answers, _ = self.samples[0]
        firms["S02"] = dict(firms["S01"], code="44440", schedule=self.days[6])
        answers["S02"] = deepcopy(answers["S01"])
        bars = self.samples[2][2]["33330"]
        bars[-1] = replace(bars[-1], o=106, h=121, l=100, c=110)
        for _, _, market, *_ in self.samples:
            market["44440"] = [replace(b, code="44440") for b in market["33330"]]
        week = next(iter(self.inspect()["effect"]["lead"]["weeks"].values()))
        self.assertLess(week["direct"]["missed_profit"], 0)
        self.assertGreater(week["replacement"]["added_profit"], 0)
        self.assertEqual(week["net"], 0)

    def test_pending_and_open_and_mismatched_score(self):
        self.samples = self.samples[:2]
        self.samples[-1][3]["S01"]["schedule"] = self.days[6]
        report = replay.compare(self.samples)
        expected = scenarios.analyze(report, self.samples, self.days, 5, 30, 100)
        group = impacts.analyze(report, self.samples, self.days, expected)["value"]
        self.assertEqual(group["effect"]["lead"]["delta"], -295)
        self.assertEqual(group["original"]["single"]["trading_yen"], 295)
        expected["rates"]["5"]["effect"]["value"]["lead"]["delta"] += 1
        with self.assertRaises(ValueError):
            impacts.analyze(report, self.samples, self.days, expected)
        expected["source"] = "other"
        with self.assertRaises(ValueError):
            impacts.analyze(report, self.samples, self.days, expected)

    def test_final_order_is_not_a_loss_and_missing_answer_is_not_recovered(self):
        self.samples[0] = (*self.samples[0][:4], None, False)
        self.samples[-1][3]["S01"]["schedule"] = self.days[8]
        group = self.inspect()
        last = list(group["effect"]["lead"]["weeks"].values())[-1]
        self.assertEqual(last["direct"]["pending"], 1)
        self.assertEqual(last["direct"]["net"], 0)
        self.assertFalse(group["filtered"]["rule"]["comparable"])

    def alternative(self):
        report = replay.compare(self.samples)
        expected = scenarios.analyze(report, self.samples, self.days, 10, 30, 100)
        groups = impacts.analyze(report, self.samples, self.days, expected, no_replacement=True)
        return groups["value"]["no_replacement"]

    def second_company(self):
        _, _, _, firms, answers, _ = self.samples[0]
        firms["S02"] = dict(firms["S01"], code="44440", schedule=self.days[6])
        answers["S02"] = deepcopy(answers["S01"])
        for _, _, market, *_ in self.samples:
            market["44440"] = [replace(b, code="44440") for b in market["33330"]]

    def test_no_replacement_can_free_the_following_week(self):
        self.second_company()
        result = self.alternative()
        row = result["accounts"]["lead"]
        self.assertEqual(row["net_yen"], -100)
        self.assertEqual(row["skip_minus_original"]["delta"], 1218.8)
        self.assertEqual(row["filtered_minus_skip"]["delta"], -1218.8)
        self.assertEqual(row["changed_orders"], [s[0] for s in self.samples[:2]])
        self.assertEqual(row["changed_fills"], [self.samples[1][0]])
        self.assertEqual(row["filtered_minus_skip"]["status"], "no_fills")
        self.assertFalse(row["comparable"])
        self.assertEqual(result["secondary"]["single"]["net_gap_yen"], -70)

    def test_first_ineligible_candidate_does_not_veto_next_one(self):
        self.second_company()
        self.samples[0][4]["S01"]["統括"]["評価"] = "見送り"
        result = self.alternative()["accounts"]
        self.assertEqual(result["lead"]["changed_orders"], [])
        self.assertEqual(result["lead"]["skip_minus_original"]["delta"], 0)
        self.assertEqual(result["rule"]["skip_minus_original"]["delta"], 1218.8)

    def test_no_replacement_keeps_missing_coverage_and_open_positions_separate(self):
        self.samples = self.samples[:2]
        self.second_company()
        self.samples[1] = (*self.samples[1][:4], None, False)
        result = self.alternative()
        self.assertFalse(result["accounts"]["lead"]["active"])
        self.assertEqual(result["accounts"]["lead"]["filtered_minus_skip"]["delta"], 290)
        self.assertIsNone(result["secondary"]["rule"]["break_even_extra_ai_yen"])
