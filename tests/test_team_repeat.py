import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import team_exchange as ex
import team_repeat as rep
import team_session as trial
from tests.test_team_exchange import Script


class RepeatedTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        info, self.cases = trial.source(None)
        self.plan = trial.plan_for(self.out, info, self.cases, "fake", {"setting": "test"})
        self.script = Script()
        self.calls = []

    def runner(self, model, job):
        self.calls.append(job["name"])
        name = job["name"].split("_trial")[0]
        if name != job["name"]:
            self.assertEqual({**job, "name": name}, self.script.jobs[name])
        return dict(text=self.script({**job, "name": name}), ms=1, input_tokens=20, output_tokens=4,
                    cached_input_tokens=0, reported_model=None)

    def test_resume_only_the_same_questions(self):
        trial.evaluate(self.out, self.plan, self.cases, 14, self.runner, probe=True)
        with self.assertRaises(ValueError):
            rep.run(self.out, None, 1, Path(__file__), "another")
        first, count = rep.sample(self.out, self.plan, self.cases, 2, self.runner)
        self.assertEqual((first["state"], count), ("held", 2))
        final, count = rep.sample(self.out, self.plan, self.cases, 8, self.runner)
        self.assertEqual((final["state"], count), ("complete", 6))
        self.assertEqual(len(set(self.calls)), 22)
        self.assertEqual(self.calls[14], "flat_reversed_trial2")
        self.assertEqual(self.calls[-1], "flat_reversed_trial3")
        self.assertEqual(final["stats"]["flat"]["mode_changed"], 6)
        self.assertEqual(final["stats"]["bear"]["no_alternative"], 1)
        self.assertNotIn("S06", final["stats"]["flat"]["rows"])
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(rep.run(self.out, None), (final, 0))
        with self.assertRaises(ValueError):
            with patch.dict(ex.CHECKS, {"T1": "changed"}):
                rep.run(self.out, None)

    def test_within_order_variation_and_unanswered(self):
        values = {"bear": ["F2", "F2", "F2"], "bear_reversed": ["F2", ex.SKIP, "F2"],
                  "flat": ["F2", "F2", "F2"], "flat_reversed": [ex.SKIP, ex.SKIP, None]}
        samples = {k: [{"S01": {ex.FOCUS: v}} if v else {} for v in series] for k, series in values.items()}
        stats = rep.summarize(self.cases, ["S01"], samples)
        self.assertEqual(stats["bear"]["varied"], 1)
        self.assertEqual(stats["bear"]["mode_changed"], 0)
        self.assertEqual(stats["flat"]["incomplete"], 1)
        self.assertEqual(stats["flat"]["compared"], 0)
        self.assertIsNone(rep.mode(["T2", "T4", ex.SKIP]))
        samples["bear"].pop()
        with self.assertRaises(ValueError):
            rep.summarize(self.cases, ["S01"], samples)

    def test_cannot_start_without_complete_original(self):
        trial.evaluate(self.out, self.plan, self.cases, 1, self.runner, probe=True)
        with self.assertRaises(ValueError):
            rep.sample(self.out, self.plan, self.cases, 8, self.runner)
        self.assertEqual(self.calls, ["single"])
