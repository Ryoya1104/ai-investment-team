from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

import team_exchange
import team_history_trial
import team_monthly_quality as quality
from tests.test_team_exchange import Script
from tests.test_team_history_trial import source


def sample():
    data = source()
    records = {}
    for d, packet in data["packets"].items():
        script = Script()
        cases = team_exchange.public_cases(packet["rows"], include_flat=True, defer_rebound=True)
        records[d] = team_history_trial.examine(cases, lambda actor, job: script(job))
    days = list(records)
    data["overlap"] = days[:1]
    records[days[1]] = dict(state="held")
    return data, records


class MonthlyQualityTest(unittest.TestCase):
    def setUp(self):
        self.data, self.records = sample()
        self.days = list(self.records)
        self.record = self.records[self.days[0]]

    def test_repeated_question_new_response_and_stable_change(self):
        rounds = self.record["dialogue"]["rounds"]
        a, b = list(rounds["opponent"])[:2]
        rounds["after"][a]["影響"] = "中立"
        rounds["control"][b]["関連"] = "別の論点"
        rounds["after"][b]["関連"] = "別の論点"
        for values in self.record["test"]["rows"].values():
            values["S01"]["仮説"]["values"] = ["支持を維持"]*2+["支持を弱める"]*2
        out = quality.audit(self.data, self.records)
        full = out["full"]
        self.assertEqual(full["states"], dict(complete=5, held=1, no_candidates=1))
        self.assertEqual(full["completed_cases"], 5)
        self.assertEqual(full["companies"], 5)
        self.assertGreater(full["issues"], full["initial"])
        self.assertEqual(full["initial"], 5)
        self.assertEqual(sum(full["categories"].values()), full["issues"])
        self.assertEqual((full["varied"], full["changed"], full["changed_only_after"]), (1, 2, 1))
        self.assertEqual(full["effect_changed_only_after"], 1)
        self.assertEqual(full["choices"]["仮説"]["unanimous_change"], 1)
        self.assertEqual(out["new_dates"]["changed"], 0)
        self.assertEqual(out["new_dates"]["choices"]["仮説"]["unanimous_change"], 0)
        self.assertEqual(out["daily"][self.days[2]], {})

    def test_inconsistent_counter_and_new_topics_rejected(self):
        for mode in ("argument", "person", "claim", "observation"):
            records = deepcopy(self.records)
            r = records[self.days[0]]
            rounds = r["dialogue"]["rounds"]
            point = next(iter(rounds["response"]))
            if mode == "argument":
                rounds["response"][point]["応答"] = "限定的・F3"
            if mode == "person":
                rounds["opponent"]["S04_T2"] = {}
            if mode == "claim":
                r["initial"]["rows"]["S01"]["強気"] = "留保"
            if mode == "observation":
                r["test"]["topics"]["S01"]["根拠資料"][point.split("_")[1]] = "OTHER"
            with self.assertRaises(ValueError):
                quality.audit(self.data, records)

    def test_disagreement_is_not_consensus_and_replay_is_offline(self):
        values = self.record["test"]["rows"]
        values["original"]["S01"]["仮説"]["values"] = ["支持を弱める"]*4
        values["peer"]["S01"]["仮説"]["values"] = ["支持を維持"]*2+["支持を弱める", "判断保留"]
        with TemporaryDirectory() as tmp:
            inputs = self.data, {}, None
            with self.assertRaises(ValueError):
                quality.evaluate(Path(tmp), inputs, save=True)
            with patch("team_monthly_trial.verified_results", return_value=self.records), \
                    patch("subprocess.run", side_effect=AssertionError):
                saved = quality.evaluate(Path(tmp), inputs, save=True)
                own = saved["daily"][self.days[0]]["S01"]["stress"]["仮説"]
                self.assertFalse(own["order_before"])
                self.assertTrue(own["models_before"])
                self.assertTrue(own["order_after"])
                self.assertTrue(own["changed"])
                self.assertFalse(own["unanimous_change"])
                self.assertEqual(saved, quality.evaluate(Path(tmp), inputs))
                self.records[self.days[1]] = dict(state="no_candidates")
                with self.assertRaises(ValueError):
                    quality.evaluate(Path(tmp), inputs)
