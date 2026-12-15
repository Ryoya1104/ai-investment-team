import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from analyst_trial import DAY, cases, check, evaluate, jobs, load_plan, prepare, protocol, run
from tests.test_lead import recommend_for
from tests.test_news_analyst import answer


class AnalystTrialTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.out = Path(directory.name)
        self.args = self.out, "fixture-model", "fixture-settings"
        self.tasks = {task.prompt: (task, expected) for task, expected in cases().values()}

    def respond(self, model, prompt):
        task, expected = self.tasks[prompt]
        obj = answer(task) if task.ai == "news" else json.loads(recommend_for(task))
        obj["verdict"] = expected
        if expected == "insufficient":
            obj["missing"] = ["利益への影響"]
        return dict(model=model, text=json.dumps(obj), tokens=90, ms=5)

    def test_pinned_jobs_partial_resume_and_reuse(self):
        runner = Mock(side_effect=self.respond)
        one = run(*self.args, runner, limit=1, repeat=2)
        self.assertEqual((one["planned"], one["started"], one["valid"]), (12, 1, 1))
        result = run(*self.args, runner, repeat=2)
        self.assertEqual(len(self.tasks), 6)
        self.assertEqual(result["matched"], 12)
        self.assertEqual((result["tokens"], result["ms"]), (1080, 60))
        self.assertEqual(result, run(*self.args, runner, repeat=2))
        self.assertEqual(runner.call_count, 12)
        for args in ((self.out, "changed", self.args[2]), (self.out, self.args[1], "v2"), self.args):
            with self.assertRaises(ValueError):
                run(*args, runner)
        self.assertEqual(runner.call_count, 12)

    def test_interrupted_claim_never_reissued(self):
        runner = Mock(side_effect=KeyboardInterrupt)
        with self.assertRaises(KeyboardInterrupt):
            run(*self.args, runner)
        self.assertEqual(check(self.out)["rows"][0]["status"], "interrupted")
        other = Mock(side_effect=self.respond)
        report = run(*self.args, other)
        self.assertEqual(report["matched"], 5)
        self.assertEqual(other.call_count, 5)
        self.assertNotIn(runner.call_args, other.call_args_list)

    def test_failures_and_invalid_answers_stay_in_denominator(self):
        with self.assertRaises(RuntimeError):
            run(*self.args, Mock(side_effect=RuntimeError("private")))
        broken = dict(model=self.args[1], text="not json", tokens=7, ms=8)
        report = run(*self.args, Mock(return_value=broken))
        self.assertEqual(report["planned"], 6)
        self.assertEqual(report["rows"][0]["status"], "failed")
        self.assertEqual(report["rows"][1]["status"], "invalid")
        self.assertEqual((report["valid"], report["matched"]), (0, 0))
        self.assertNotIn("private", next(self.out.glob("responses/T1-1/*.json")).read_text(encoding="utf-8"))

    def test_model_mismatch_and_wrong_metadata(self):
        bad_model = Mock(return_value=dict(model="other", text="{}", tokens=1, ms=1))
        for _ in range(2):
            with self.assertRaises(ValueError):
                run(*self.args, bad_model)
        self.assertEqual(bad_model.call_count, 1)
        self.assertEqual(check(self.out)["rows"][0]["status"], "wrong_model")
        with self.assertRaises(ValueError):
            run(self.out / "other", *self.args[1:], Mock(return_value=dict(model="other", text="{}")))

    def test_corrupt_history_blocks_more_calls(self):
        prepare(*self.args)
        self.assertEqual(check(self.out)["started"], 0)
        runner = Mock(side_effect=self.respond)
        run(*self.args, runner, limit=1)
        _, folder, _ = next(jobs(self.out, load_plan(self.out)))
        path = folder / (DAY + ".json")
        data = json.loads(path.read_text(encoding="utf-8"))
        data["response"]["tokens"] = 1000
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ValueError):
            run(*self.args, runner)
        self.assertEqual(runner.call_count, 1)

    def test_wrong_verdict_and_invalid_citation_are_different(self):
        def swapped(model, prompt):
            res = self.respond(model, prompt)
            obj = json.loads(res["text"])
            obj["verdict"] = "not_recommend"
            if self.tasks[prompt][0].ai == "breakout":
                obj["evidence"][0]["value"] = "unknown"
            return dict(res, text=json.dumps(obj))

        one, two = run(*self.args, swapped, limit=2)["rows"][:2]
        self.assertEqual(one["status"], "valid")
        self.assertFalse(one["matched"])
        self.assertEqual(two["status"], "invalid")
        self.assertFalse(two["matched"])

    def test_completion_marker_without_accepting_extraneous_text(self):
        task, expected = cases()["T1"]
        text = self.respond(self.args[1], task.prompt)["text"]
        self.assertEqual(evaluate(task, text + " [end of text]\n"), (expected, []))
        self.assertTrue(evaluate(task, text + " other text")[1])
        self.assertTrue(evaluate(task, text + text)[1])

    def test_regrade_does_not_allow_a_new_prompt_or_another_call(self):
        runner = Mock(side_effect=self.respond)
        prior = run(*self.args, runner, limit=1)
        updated = protocol(*self.args[1:])
        updated["version"]["analyst_trial.py"] = "another-checker"
        with patch("analyst_trial.protocol", return_value=updated):
            with self.assertRaises(ValueError):
                check(self.out)
            report = check(self.out, regrade=True)
            self.assertTrue(report["regraded"])
            self.assertEqual(report["rows"], prior["rows"])
            updated["tasks"]["T1"]["expected"] = "not_recommend"
            with self.assertRaises(ValueError):
                check(self.out, regrade=True)
        self.assertEqual(runner.call_count, 1)
        self.assertEqual(check(self.out), prior)
