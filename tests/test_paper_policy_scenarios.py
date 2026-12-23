from copy import deepcopy
from dataclasses import replace
from unittest import TestCase

import paper_book as book
import paper_policy_calendar as calendar
import paper_policy_replay as replay
import paper_policy_scenarios as scenarios
from swing.synthetic import business_dates


class ScenarioTest(TestCase):
    def setUp(self):
        self.samples = list(replay.demo())
        self.days = business_dates(self.samples[0][0], 12)
        for sample in self.samples:
            sample[3]["S01"]["schedule"] = self.days[-1]
        self.samples[0][3]["S01"]["schedule"] = self.days[5]

    def run_case(self, fee=10):
        report = replay.compare(self.samples)
        before = deepcopy((report, self.samples, book.RULES))
        result = scenarios.analyze(report, self.samples, self.days, fee, 30, 100)
        self.assertEqual(before, (report, self.samples, book.RULES))
        return result

    def test_avoided_loss_at_two_rates_and_no_double_charging(self):
        result = self.run_case()
        base, high = (result["rates"][k] for k in ("5", "10"))
        original = calendar.analyze(replay.compare(self.samples), self.samples, self.days)
        self.assertEqual(base["effect"]["value"]["lead"]["delta"], original["accounts"]["value"]["lead"]["delta"])
        row = high["effect"]["value"]["lead"]
        self.assertEqual((row["delta"], row["new_net"], row["old_net"]), (1218.8, -100, -1318.8))
        self.assertEqual(row["new_drawdown_pct"], 0.033)
        self.assertEqual(sum(row["weeks"].values()), row["delta"])
        self.assertEqual(row["later_changes"], [self.days[1]])
        self.assertFalse(row["comparable"])
        secondary = high["filtered"]["secondary"]["value"]["single"]
        self.assertEqual(secondary["net_gap_yen"], -70)
        self.assertIsNone(secondary["break_even_extra_ai_yen"])

    def test_capital_constraint_erases_effect_at_higher_rate(self):
        self.samples = self.samples[:2]
        for _, _, market, firms, *_ in self.samples:
            market["33330"] = [replace(b, o=2998, h=3001, l=2990, c=2998,
                                       value=300000000) for b in market["33330"]]
            firms["S01"]["screen"].update(limit=2998, stop=2980, width=18)
        rates = self.run_case()["rates"]
        self.assertEqual(rates["5"]["effect"]["value"]["lead"]["delta"], 149.9)
        high = rates["10"]["effect"]["value"]["lead"]
        self.assertEqual((high["delta"], high["removed_orders"]), (0, []))

    def test_missing_answers_survive_filter_and_invalid_inputs_fail(self):
        self.samples[0] = (*self.samples[0][:4], None, False)
        result = self.run_case(5)
        self.assertEqual(list(result["rates"]), ["5"])
        self.assertTrue(result["rates"]["5"]["filtered"]["incomplete_coverage"])
        for bad in ((4, 0, 0), (5, -1, 0), (5, 0, float("nan")), (True, 0, 0)):
            with self.assertRaises(ValueError):
                scenarios.validate(*bad)
        report = replay.compare(self.samples)
        report["accounts"]["value"]["lead"]["net"] += 1
        with self.assertRaises(ValueError):
            scenarios.analyze(report, self.samples, self.days, 10, 30, 100)
