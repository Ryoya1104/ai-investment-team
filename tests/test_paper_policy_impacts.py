from copy import deepcopy
from dataclasses import replace
from unittest import TestCase

import paper_policy_impacts as impacts
import paper_policy_replay as replay
import paper_policy_scenarios as scenarios
import paper_policy_series as series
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

    def test_selected_no_replacement_keeps_ai_fee_and_reconciles_marked_weeks(self):
        self.second_company()
        selected = [dict(no_replacement=self.alternative())]
        test = dict(net_yen=-1318.8, drawdown_pct=0.44, policy="value")
        fixed = dict(tests=[test], net_yen=test["net_yen"])
        trial = series.no_replacement(selected, fixed)
        self.assertEqual(trial["net_yen"], -100)
        self.assertEqual(trial["gross_delta"], 1200)
        self.assertEqual(trial["fee_delta"], -18.8)
        self.assertEqual(trial["delta"], 1218.8)
        self.assertEqual(sum(trial["marked_weeks"].values()), 1218.8)
        self.assertFalse(trial["comparable"])
        test["net_yen"] += 1
        with self.assertRaises(ValueError):
            series.no_replacement(selected, fixed)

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

    def replay_week(self, rate=10):
        report = replay.compare(self.samples)
        saved = scenarios.analyze(report, self.samples, self.days, rate, 30, 100)
        frozen = deepcopy((self.samples, report, saved))
        results = impacts.analyze(report, self.samples, self.days, saved, replay_weeks=True)
        self.assertEqual((self.samples, report, saved), frozen)
        return results["value"]["replay"]

    def test_calendar_replay_is_not_subtraction_when_next_week_uses_slot(self):
        self.samples[1][3]["S01"]["screen"].update(limit=98, stop=86, width=10)
        calendar = self.replay_week(5)["calendar"]
        week = calendar["weeks"]["2026-W10"]
        self.assertEqual(week["attributed"], 1209.4)
        self.assertEqual(week["effect"], 1000.7)
        self.assertEqual(week["remaining"], 0)
        self.assertEqual(week["path_delta"], 208.7)
        self.assertEqual(week["later_orders"], [self.days[1]])
        self.assertEqual(week["changed_fills"], self.days[1:3])
        self.assertEqual(week["net_yen"], -1309.4)
        self.assertTrue(calendar["comparable"])

    def test_ai_replay_keeps_lead_cost_and_friday_fill_in_next_week(self):
        self.samples[0][3]["S01"]["schedule"] = self.days[-1]
        pair = self.replay_week()["single"]
        week = pair["weeks"]["2026-W10"]
        self.assertEqual(week["effect"], -1218.8)
        self.assertEqual(week["remaining"], -70)
        self.assertEqual(week["net_yen"], -100)
        self.assertEqual(week["changed_fills"], [self.days[1]])
        self.assertEqual(week["path_delta"], 0)
        self.assertFalse(pair["comparable"])
        self.assertIsNone(pair["minimum_remaining"])

    def test_reversion_does_not_restore_missing_answers_or_rewrite_prior_fills(self):
        self.samples[0] = (*self.samples[0][:4], None, False)
        result = self.replay_week()
        self.assertFalse(result["rule"]["comparable"])
        self.assertEqual(result["single"]["weeks"]["2026-W10"]["effect"], 0)
        self.assertEqual(result["rule"]["weeks"]["2026-W10"]["changed_orders"], [])
        self.assertFalse(result["calendar"]["comparable"])

    def test_switch_reverts_selection_not_role_and_checks_target(self):
        self.samples[1][3]["S01"]["screen"].update(limit=98, stop=86, width=10)
        report = replay.compare(self.samples)
        saved = scenarios.analyze(report, self.samples, self.days, 5, 30, 100)
        result = impacts.analyze(report, self.samples, self.days, saved, replay_weeks=True)
        pair = result["switch"]["versus_value"]
        self.assertEqual(pair["weeks"]["2026-W11"]["avoided_loss"], 208.7)
        self.assertEqual(pair["replay"]["weeks"]["2026-W10"]["effect"], 0)
        row = pair["replay"]["weeks"]["2026-W11"]
        self.assertEqual(row["remaining"], 0)
        self.assertEqual(row["effect"], 208.7)
        self.assertEqual(row["net_yen"], -308.7)
        self.assertFalse(pair["comparable"])  # 切替側に約定なし
        saved["rates"]["5"]["filtered"]["primary"]["net_gap_yen"] += 1
        with self.assertRaises(ValueError):
            impacts.analyze(report, self.samples, self.days, saved)

    def test_charge_both_fills_to_signal_week_and_only_buy_for_open(self):
        result = self.inspect()
        first, second = result["effect"]["lead"]["weeks"].values()
        self.assertEqual(first["fee_delta"], -18.8)
        self.assertEqual(first["open_fee_delta"], 0)
        self.assertEqual(second["fee_delta"], 0)
        self.samples = self.samples[:2]
        row = next(iter(self.inspect()["original"]["single"]["weeks"].values()))
        self.assertEqual(row["fee_delta"], 10)
        self.assertEqual(row["open_fee_delta"], 10)
        self.assertEqual(row["net"] + row["fee_delta"], 300)

    def test_refuse_inconsistent_fees(self):
        account = replay.compare(self.samples)["accounts"]["value"]["lead"]
        account["fees"] += 1
        with self.assertRaises(ValueError):
            impacts.weekly_fees(account)

    def test_review_difference_and_later_holding_are_separate(self):
        self.samples[0][4]["S01"]["統括"]["評価"] = "見送り"
        self.samples[1][3]["S01"]["screen"].update(limit=98, stop=86, width=10)
        group = self.inspect()
        first, second = group["original"]["rule"]["weeks"].values()
        self.assertEqual(first["by_review"]["different"]["avoided_loss"], 1218.8)
        self.assertEqual(second["by_review"]["both_holding"]["added_loss"], -217.4)
        filtered = group["filtered"]["rule"]["weeks"]
        self.assertFalse(any(row["by_review"] for row in filtered.values()))

    def test_unanswered_is_not_a_review_rejection(self):
        self.samples[0] = (*self.samples[0][:4], None, False)
        first = next(iter(self.inspect()["original"]["rule"]["weeks"].values()))
        self.assertEqual(set(first["by_review"]), {"missing_answers"})
        self.assertEqual(first["by_review"]["missing_answers"]["control_only"], 1)

    def test_agreement_replays_next_candidate_and_keeps_the_period_charge(self):
        self.second_company()
        self.samples[0][4]["S02"]["分析"]["評価"] = "候補"
        saved = deepcopy(self.samples)
        after = replay.compare(self.samples)
        price = impacts.cost.adjust(after["accounts"]["value"]["lead"], 0, 100)
        trial = impacts.agreement_trial(self.samples, after, "value", price)
        self.assertEqual(self.samples, saved)
        self.assertEqual(trial["changed_fills"], [self.days[1]])
        self.assertEqual(trial["status"], "compared")
        self.assertEqual(trial["net_yen"], -1309.4)
        first = next(iter(trial["weeks"].values()))
        self.assertEqual(first["added_loss"], -1209.4)
        self.assertEqual(first["avoided_loss"], 1209.4)
        with self.assertRaises(ValueError):
            impacts.agreement_trial(self.samples, after, "value", dict(price, net_yen=0))

    def test_agreement_is_not_an_override_of_lead_veto(self):
        for sample in self.samples:
            sample[4]["S01"]["分析"]["評価"] = "候補"
            sample[4]["S01"]["統括"]["評価"] = "見送り"
        after = replay.compare(self.samples)
        price = impacts.cost.adjust(after["accounts"]["value"]["lead"], 0, 100)
        trial = impacts.agreement_trial(self.samples, after, "value", price)
        self.assertEqual(trial["net_yen"], -100)
        self.assertEqual(trial["status"], "no_fills")
        self.assertFalse(trial["changed_orders"])
