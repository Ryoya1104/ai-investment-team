import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swing.forward import digest
import team_debate_run as trial
from tests.test_team_reply_questions import fixture


class DebateRunTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.args = SimpleNamespace(input=self.root/"input", folder=self.root, revised=None, supplement=False)
        self.config = {"test": "fixture"}
        self.day = "2026-02-03"
        data, self.rows = fixture()
        proof = dict(mode="live", date=self.day)
        self.spec = dict(models=list(trial.preopen.MODELS), initial="base", source="original")
        packet = self.root, self.config, {self.day: (self.spec, data)}, None
        original = dict(proof, original=digest(proof), daily={self.day: dict(rows=self.rows)})
        numbers = {k: dict(code=r["code"], revised="-0.12", move=1) for k, r in self.rows.items()}
        prices = dict(proof, source=digest(proof), daily={self.day: numbers})
        self.count = 0
        for name, value in ((trial.support, (*packet, proof)), (trial.first, (*packet, original)),
                            (trial.evidence, (self.root, prices))):
            mock = patch.object(name, "inspect" if name is trial.support else "examine", return_value=value)
            self.addCleanup(mock.stop)
            mock.start()
        self.connect = Mock(return_value=(self.config, self.answer))

    def answer(self, model, job):
        self.count += 1
        data = {label: {key: entry["enum"][0] for key, entry in rule["properties"].items()}
                for label, rule in job["schema"]["properties"].items()}
        return dict(text=json.dumps(data), ms=1, input_tokens=1, output_tokens=1,
                    cached_input_tokens=0, reported_model=model)

    def start(self, n):
        return trial.run(self.args, n, connect=self.connect)

    def test_read_only_resume_and_replay(self):
        self.assertEqual(self.start(0)["step"], "prepare")
        self.assertEqual(list(self.root.iterdir()), [])
        self.connect.assert_not_called()
        first = self.start(5)
        self.assertEqual(first["state"], "ready")
        self.assertEqual(first["fresh"], 5)
        self.assertEqual(self.start(0)["step"], trial.questions.NAME)
        next_step = self.start(7)
        self.assertEqual(next_step["step"], trial.context.NAME)
        self.assertEqual(next_step["fresh"], 7)
        more = self.start(14)
        self.assertEqual(more["step"], trial.limits.NAME)
        self.assertEqual(more["fresh"], 14)
        done = self.start(32)
        self.assertEqual(done["state"], "complete")
        self.assertEqual(done["fresh"], 6)
        self.assertEqual(self.count, 32)
        self.connect.reset_mock()
        prior = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        for amount in (0, 32):
            review = self.start(amount)
            self.assertEqual(review["fresh"], 0)
            self.assertEqual(review["results"], done["results"])
        self.assertEqual(prior, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.connect.assert_not_called()

    def test_no_replies_or_bad_limit(self):
        self.rows["S01"].update(status="no_claim")
        for n in (-1, 33, True):
            with self.assertRaises(ValueError):
                self.start(n)
        info = self.start(32)
        self.assertEqual(info["state"], "complete")
        self.assertTrue(all(v["state"] == "not_applicable" for v in info["results"].values()))
        self.connect.assert_not_called()

    def test_failure_and_interruption_cannot_be_resent(self):
        def fail(*args):
            self.count += 1
            raise TimeoutError()

        self.connect.return_value = self.config, fail
        for cap in (10, 10, 0):
            self.assertEqual(self.start(cap)["state"], "held")
        self.assertEqual(self.count, 1)
        self.connect.return_value = self.config, self.answer
        path = self.root/self.day/trial.questions.NAME/"original"/"calls"/"alone"
        (path/(self.day+".json")).unlink()
        self.assertEqual(self.start(32)["state"], "held")
        self.assertEqual(self.count, 1)

    def test_settings_or_missing_material_aborts(self):
        self.start(2)
        self.connect.return_value = dict(other=True), self.answer
        with self.assertRaises(ValueError):
            self.start(1)
        (self.root/"first-reply"/(self.day+".json")).unlink()
        with self.assertRaises(ValueError):
            self.start(1)
        self.assertEqual(self.count, 2)

    def test_gap_in_attempts_cannot_turn_into_new_work(self):
        self.start(3)
        first = self.root/self.day/trial.questions.NAME/"original"/"calls"/"alone"
        first.rename(self.root/"detached")
        with self.assertRaises(ValueError):
            self.start(10)
        self.assertEqual(self.count, 3)

    def test_each_side_can_change_one_condition_within_original_budget(self):
        self.args.conditions = True
        self.assertEqual(self.start(0)["step"], "prepare")
        part = self.start(27)
        self.assertEqual((part["step"], part["fresh"]), (trial.changes.NAME, 27))
        self.args.conditions = False
        with self.assertRaises(ValueError):
            self.start(32)
        prior = trial.limits.prepare(self.args)
        with self.assertRaises(ValueError):
            trial.limits.conduct(prior)
        self.args.conditions = True
        result = self.start(32)
        self.assertEqual(result["fresh"], 5)
        self.assertEqual(result["results"][trial.changes.NAME]["requests"], 8)
        self.assertEqual(result["results"][trial.changes.NAME]["counts"]["responses"], 2)
        self.assertNotIn(trial.limits.NAME, result["results"])
        self.assertEqual(self.start(0)["results"], result["results"])
        self.assertEqual(self.start(32)["fresh"], 0)
        self.assertEqual(self.count, 32)
        (self.root/self.day/trial.changes.NAME/"original"/"calls"/"alone").rename(self.root/"other")
        with self.assertRaises(ValueError):
            self.start(32)

    def test_previous_choice_prevents_another_eight(self):
        self.assertEqual(self.start(32)["state"], "complete")
        self.args.conditions = True
        with self.assertRaises(ValueError):
            self.start(8)
        with self.assertRaises(ValueError):
            trial.changes.conduct(trial.changes.prepare(self.args))
        self.assertEqual(self.count, 32)
