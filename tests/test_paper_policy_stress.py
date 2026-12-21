from dataclasses import replace
from unittest import TestCase

import paper_policy_stress as stress
from paper_policy_replay import compare, demo, BENCH


class StressTest(TestCase):
    def test_costs_and_gaps_when_paths_unchanged(self):
        samples = list(demo())
        report = compare(samples)
        result = stress.analyze(report, samples, 10)
        row = result["accounts"]["value"]["lead"]
        self.assertEqual(row["fixed_net"], -1218.8)
        self.assertEqual(row["rerun_net"], -1218.8)
        self.assertEqual(row["order_changes"], [])
        self.assertEqual(result["primary"]["delta"], 0)
        self.assertEqual(result["secondary"]["value"]["single"]["status"], "no_fills")
        self.assertEqual(stress.book.RULES["fee_bps"], 5)
        self.assertEqual(report, compare(samples))

    def test_funds_change_next_order_and_holding(self):
        samples = list(demo())[:2]
        for i, (_, _, market, firms, _, _) in enumerate(samples):
            market["33330"] = [replace(b, o=2998, h=3001, l=2990, c=2998,
                                       value=300000000) for b in market["33330"]]
            firms["S01"]["screen"].update(limit=2998-i*3, stop=2980, width=18)
        report = compare(samples)
        result = stress.analyze(report, samples, 10)
        row = result["accounts"]["value"]["lead"]
        self.assertEqual(row["fixed_net"], -299.8)
        self.assertEqual(row["rerun_net"], 0)
        self.assertEqual(row["order_changes"], [s[0] for s in samples])
        self.assertEqual(row["fill_changes"], [samples[1][0]])
        self.assertTrue(row["pending"])
        self.assertEqual(row["path_delta"], 299.8)
        self.assertEqual(row["fees"], 0)

    def test_zero_addition_reproduces_all_six_and_marks_coverage(self):
        samples = list(demo())
        samples[-1] = (*samples[-1][:-1], True)
        report = compare(samples)
        result = stress.analyze(report, samples, 5)
        self.assertTrue(result["incomplete_coverage"])
        for policy, group in result["accounts"].items():
            for arm, row in group.items():
                self.assertEqual(row["order_changes"], [])
                self.assertEqual(row["fill_changes"], [])
                self.assertEqual(row["rerun_net"], report["accounts"][policy][arm]["net"])

    def test_risk_cap_can_block_even_when_cash_is_sufficient(self):
        samples = list(demo())[:1]
        samples[0][3]["S01"]["screen"].update(limit=1000, stop=941, width=59)
        result = stress.analyze(compare(samples), samples, 10)
        row = result["accounts"]["value"]["rule"]
        self.assertEqual(row["order_changes"], [samples[0][0]])
        self.assertFalse(row["pending"])
        self.assertEqual(row["path_delta"], 0)

    def test_invalid_and_mismatched_inputs(self):
        samples = list(demo())
        report = compare(samples)
        for value in (4, -1, 5.5, float("inf"), True):
            with self.assertRaises(ValueError):
                stress.analyze(report, samples, value)
        samples[0][2][BENCH].pop()
        with self.assertRaises(ValueError):
            stress.analyze(report, samples, 10)
