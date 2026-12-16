from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from swing.forward import digest
import team_elements
import team_exchange as ex
import team_note_probe
import team_session
import team_version_trial as trial
from tests.test_team_exchange import Script
from tests.test_team_risk_probe import answer


class TermsTest(unittest.TestCase):
    def setUp(self):
        self.meta, self.old = team_session.source(None)
        self.flags = {"S08": ["SigChgInC"]}
        self.new = ex.financial_cases(self.old, self.flags)

    def test_each_role_and_hidden_notes(self):
        script = Script()
        result = ex.review(self.new, script, probe=True)
        self.assertTrue(result["complete"])
        for name in ("fundamental", "single", "bull", "bear", "reply", "risk", "lead"):
            prompt = script.jobs[name]["prompt"]
            self.assertIn("通期営業利益の会社予想は同一年度の前回公表比で", prompt)
            self.assertIn("連結範囲の重要な変更。増減への寄与は不明", prompt)
            self.assertNotIn("SigChgInC", prompt)
            self.assertNotIn("会計方針変更など", prompt)
        self.assertNotIn("通期営業利益", script.jobs["trend"]["prompt"])
        self.assertIn("連結範囲", team_elements.evidence(self.new["S08"], "F5"))
        self.assertNotIn("連結範囲", team_elements.evidence(self.old["S08"], "F5"))
        flags = {k: self.flags.get(k, []) for k in self.new}
        queries = team_note_probe.extract(self.new, flags)
        hidden = team_note_probe.request(queries, False, False)["prompt"]
        self.assertIn("種類不明", hidden)
        self.assertNotIn("連結範囲の重要な変更", hidden)

    def test_directions_and_reject_unknown_flags(self):
        for i, result in enumerate(("下方修正", "同額", "上方修正")):
            case = dict(signs={"F4": i-1})
            self.assertIn(result, ex.observation(dict(case, forecast=True), "F4"))
            self.assertNotIn("通期営業利益", ex.observation(case, "F4"))
        for invalid in ({}, {"S08": []}, {"S08": ["自由な説明"]}, {"S08": ["RetroRst"] * 2},
                        dict(self.flags, S07=["ChgAcEst"])):
            with self.assertRaises(ValueError):
                ex.financial_cases(self.old, invalid)

    def test_only_identical_questions_are_reused(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            old_script, new_script = Script(), Script()
            plan = team_session.plan_for(out, self.meta, self.old, "gpt-a", {"cli": "test"})
            first, _ = team_session.evaluate(out, plan, self.old, 14, lambda model, job:
                                             answer(model, old_script(job)), probe=True)
            before = digest(first)
            args = out, plan, first, self.meta, self.new
            result, n = trial.study(*args, 14, lambda model, job: answer(model, new_script(job)))
            self.assertEqual(result["state"], "complete")
            reused = {v["name"] for v in result["reused"]}
            self.assertEqual(reused, {"trend", "breakout", "rebound", "news"})
            self.assertEqual(n, 14-len(reused))
            self.assertFalse(reused & new_script.jobs.keys())
            self.assertEqual(trial.study(*args), (result, 0))
            self.assertEqual(digest(first), before)

    def test_no_changes_to_time_or_budget(self):
        before = dict(report=dict(cutoff="t", rows={"S01": {}}), version=1, budget=dict(capital=10))
        after = deepcopy(before)
        after.update(version=4)
        trial.verify(before, after)
        for patch in (dict(version=3), dict(budget=dict(capital=11)), dict(report=dict(before["report"], cutoff="u"))):
            with self.assertRaises(ValueError):
                trial.verify(before, dict(after, **patch))
