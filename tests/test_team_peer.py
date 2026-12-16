import json
import tempfile
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import team_cross as cross
import team_peer as peer
import team_session as trial
from tests.test_team_exchange import Script


class PeerFixture:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        meta, self.cases = trial.source(None)
        self.plan = trial.plan_for(self.root, meta, self.cases, "first-model", {"test": 1})
        self.script = Script()
        self.base, _ = trial.evaluate(self.root, self.plan, self.cases, 14, self.invoke, probe=True)
        self.original, _ = cross.evaluate(self.root, self.plan, self.cases, self.base, {}, 5, self.invoke)

    def invoke(self, model, job):
        text = self.script(job)
        return self.wrap(text)

    def wrap(self, text):
        return dict(text=text, ms=3, reported_model=None, input_tokens=5, output_tokens=2,
                    cached_input_tokens=0)


class PeerTest(PeerFixture, unittest.TestCase):
    def test_question_identity_independence_and_replay(self):
        initial = deepcopy(self.base)
        calls = []

        def runner(model, job):
            calls.append(job["name"])
            self.assertEqual(model, "second-model")
            self.assertEqual(job, self.script.jobs[job["name"]])
            return self.invoke(model, job)

        args = (self.root, self.plan, self.cases, self.base, {}, "second-model")
        held, n = peer.evaluate(*args, 1, runner)
        self.assertEqual((n, held["state"]), (1, "held"))
        result, n = peer.evaluate(*args, 5, runner)
        self.assertEqual((n, result["state"]), (5, "complete"))
        self.assertEqual(calls, ["single", "bear", "bear_reversed", "first", "reverse", "again"])
        self.assertEqual(result["changes"]["grade_changes"], [])
        self.assertEqual(self.base, initial)
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(peer.evaluate(*args), (result, 0))
        with self.assertRaises(ValueError):
            peer.alternate(self.plan, self.plan["model"])
        with self.assertRaises(ValueError):
            peer.evaluate(*args[:-1], "unrelated", 6, runner)
        self.assertEqual(len(calls), 6)

    def test_stable_differences_and_unstable_are_separate(self):
        def runner(model, job):
            data = json.loads(self.script(job))
            if job["name"] in ("first", "reverse", "again"):
                data["S01"]["F2"] = cross.GRADES[1]
            if job["name"] == "first":
                data["S03"]["F1"] = cross.GRADES[-1]
            return self.wrap(json.dumps(data))
        result, _ = peer.evaluate(self.root, self.plan, self.cases, self.base, {}, "second-model", 6, runner)
        changes = result["changes"]
        self.assertEqual(changes["grade_changes"], ["S01/F2", "S03/F1"])
        self.assertEqual(changes["both_stable_different"], ["S01/F2"])
        self.assertEqual(changes["peer_varied"], ["S03/F1"])

    def test_bad_or_changed_request(self):
        def runner(model, job):
            if job["name"] == "single":
                return self.wrap("{}")
            return self.invoke(model, job)
        args = (self.root, self.plan, self.cases, self.base, {}, "second-model")
        result, _ = peer.evaluate(*args, 6, runner)
        self.assertEqual(result["state"], "held")
        self.assertIsNone(result["changes"])
        with self.assertRaises(ValueError):
            peer.locked_call(self.root, self.plan["date"], None)({"name": "single", "prompt": "new"})
