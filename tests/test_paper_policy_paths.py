from dataclasses import replace
from unittest import TestCase

import paper_policy_replay as replay
import paper_policy_stress as stress


class PathTest(TestCase):
    def varying(self):
        samples = list(replay.demo())
        # 始値100で約定。高値111が安値98より先なら101で当日決済。
        for sample in samples[1:]:
            bars = sample[2]["33330"]
            bars[1] = replace(bars[1], h=111)
        return samples

    def test_sale_timing_frees_slot_and_flips_sign(self):
        samples = self.varying()
        original = replay.compare(samples)
        result = stress.analyze(original, samples, 10, paths=True)
        row = result["paths"]["10"]["accounts"]["value"]["lead"]
        self.assertEqual(row["exit_changes"], [samples[0][0]])
        self.assertIn(samples[1][0], row["order_changes"])
        self.assertEqual(row["low_net"], -1218.8)
        self.assertEqual(row["high_net"], 79.9)
        self.assertTrue(row["reversed"])
        self.assertEqual(result["paths"]["5"]["accounts"]["value"]["lead"]["high_net"], 89.95)
        self.assertEqual(original, replay.compare(samples))
        self.assertEqual(stress.book.RULES["path"], "low_first")
        self.assertEqual(stress.book.RULES["fee_bps"], 5)

    def test_intraday_limit_excludes_high_before_fill(self):
        samples = self.varying()[:2]
        bars = samples[1][2]["33330"]
        bars[1] = replace(bars[1], o=101)
        result = stress.analyze(replay.compare(samples), samples, 5, paths=True)
        self.assertEqual(list(result["paths"]), ["5"])
        row = result["paths"]["5"]["accounts"]["value"]["lead"]
        self.assertEqual((row["low_net"], row["high_net"]), (295, 295))
        self.assertEqual(row["exit_changes"], [])
        self.assertFalse(row["reversed"])

    def test_control_gap_reversal_and_missing_data(self):
        samples = self.varying()
        samples[0][4]["S01"]["分析"]["評価"] = "候補"
        samples[0][4]["S01"]["統括"]["評価"] = "保留"
        samples[1][3]["S01"]["screen"].update(limit=98, stop=86, width=10)
        result = stress.analyze(replay.compare(samples), samples, 5, paths=True)
        pair = result["paths"]["5"]["secondary"]["value"]["single"]
        self.assertGreater(pair["low_delta"], 0)
        # どちらの決済も変わる。当初の差は縮むが、この時点では符号は同じ。
        self.assertEqual(pair["high_delta"], 1.2)
        self.assertFalse(pair["reversed"])
        for sample in samples[1:]:
            bars = sample[2]["33330"]
            bars[1] = replace(bars[1], h=112)
        result = stress.analyze(replay.compare(samples), samples, 5, paths=True)
        pair = result["paths"]["5"]["secondary"]["value"]["single"]
        self.assertEqual(pair["high_delta"], -98.75)
        self.assertTrue(pair["reversed"])
        samples[-1] = (*samples[-1][:-1], True)
        result = stress.analyze(replay.compare(samples), samples, 5, paths=True)
        self.assertTrue(result["incomplete_coverage"])
        self.assertIsNone(result["paths"]["5"]["secondary"]["value"]["single"]["reversed"])

    def test_no_fill_status_and_open_in_one_path(self):
        samples = self.varying()[:2]
        data = stress.analyze(replay.compare(samples), samples, 5, paths=True)
        scenario = data["paths"]["5"]
        self.assertEqual(scenario["accounts"]["switch"]["lead"]["exit_changes"], [samples[0][0]])
        self.assertIsNone(scenario["secondary"]["switch"]["single"]["reversed"])
        self.assertIsNone(scenario["primary"]["reversed"])
