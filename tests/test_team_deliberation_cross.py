from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_deliberation as trial
import team_deliberation_cross as study
from tests.test_team_deliberation import sample, invoke, answer


class TestCross(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.packet, self.first, self.data = sample()
        self.day = self.packet["date"]
        self.packets = {self.day: trial.sample(self.day, self.packet, self.first, self.data, "filing")}
        self.calls = {}

        def observe(model, job):
            self.calls[job["name"]] = job
            return invoke(model, job)

        self.previous, _ = trial.conduct(self.root, self.packets, {}, 8, observe)
        self.samples = study.setup(self.packets, self.previous)

    def test_six_isolated_requests(self):
        calls = []

        def observe(model, job):
            earlier = self.calls[job["name"]]
            self.assertEqual(job, dict(earlier, prompt=earlier["prompt"].replace(trial.TIMING, "")))
            for value in (self.day, "NEVER_SEND", "90120", trial.TIMING):
                self.assertNotIn(value, job["prompt"])
            self.assertEqual(model, trial.MODELS[0])
            self.assertEqual(job["schema"]["properties"]["優先"]["enum"], ["留保"])
            calls.append(job["name"])
            return invoke(model, job)

        end, n = study.conduct(self.root, self.samples, {}, 6, observe)
        self.assertEqual(n, 6)
        self.assertEqual(calls, list(study.ARMS))
        self.assertEqual(end[self.day]["state"], "complete")
        self.assertEqual(study.prepare(self.root, self.packets, {}), (self.samples, self.previous))
        self.assertEqual(study.conduct(self.root, self.samples, {}), (end, 0))

    def test_incomplete_or_tampered(self):
        for key in ("status", "request", "actor"):
            changed = deepcopy(self.previous)
            changed[self.day]["logs"][-1][key] = "invalid"
            with self.assertRaises(ValueError):
                study.setup(self.packets, changed)
        edited = deepcopy(self.samples)
        inputs = edited[self.day][1]
        inputs["inputs"]["team"]["S01"]["強気"] = "unknown"
        with self.assertRaises(ValueError):
            study.examine(inputs, answer)
        with self.assertRaises(ValueError):
            study.conduct(self.root, edited, {})
        bad = study.examine(self.samples[self.day][1], lambda role, job: "{}")
        self.assertEqual(bad["state"], "held")
        self.previous[self.day]["state"] = "held"
        with self.assertRaises(ValueError):
            study.setup(self.packets, self.previous)

    def test_no_discussion_no_new_request(self):
        blank = dict(self.data, topics={}, rounds={})
        packet = {self.day: trial.sample(self.day, self.packet, self.first, blank, "filing")}
        before, _ = trial.conduct(self.root/"empty", packet, {}, 2, invoke)
        study_group = study.setup(packet, before)
        self.assertEqual(study.maximum(study_group), 0)
        with self.assertRaises(ValueError):
            study.conduct(self.root, study_group, {}, 1, invoke)
        records, n = study.conduct(self.root, study_group, {})
        self.assertEqual(n, 0)
        self.assertEqual(records[self.day]["state"], "not_applicable")

    def test_partial_and_replay(self):
        with self.assertRaises(ValueError):
            study.conduct(self.root, self.samples, {}, 7, invoke)
        partial, n = study.conduct(self.root, self.samples, {}, 2, invoke)
        self.assertEqual((n, partial[self.day]["state"]), (2, "held"))
        args = ["--input", "dummy", "--folder", self.tmp.name]
        with patch.object(trial, "inputs", return_value=(self.root, self.packets, {}, {})):
            self.assertEqual(study.main([*args, "--inspect"]), 0)
            self.assertEqual(study.main(args), 1)
            done, resumed = study.conduct(self.root, self.samples, {}, 4, invoke)
            self.assertEqual((resumed, done[self.day]["state"]), (4, "complete"))
            self.assertEqual(study.main(args), 0)
