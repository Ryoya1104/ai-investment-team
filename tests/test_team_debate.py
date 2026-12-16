import json
import tempfile
import unittest
from pathlib import Path

import light_brief
from team_debate import discuss, parse
from team_trial import Session


def fixture(job):
    properties = job["schema"]["properties"]
    return json.dumps({k: v["enum"][0] if "enum" in v else "架空の意見" for k, v in properties.items()})


class DebateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            cls.old, cls.brief = light_brief.demo(Path(folder))

    def test_independent_then_replies_and_held(self):
        jobs = []

        def call(job):
            jobs.append(job)
            return fixture(job)

        result = discuss(self.brief, call)
        self.assertEqual(len(jobs), 13)
        self.assertEqual(result["S02"]["views"]["fundamental"]["status"], "held")
        self.assertEqual(result["S01"]["status"], "debated")
        self.assertEqual(list(result["S01"]["debate"]), ["bull", "bear", "reply"])
        self.assertNotIn("trend.level", jobs[1]["prompt"])
        self.assertIn('"bull"', jobs[5]["prompt"])
        self.assertIn('"bear"', jobs[6]["prompt"])
        self.assertNotIn("S02", jobs[6]["prompt"])
        self.assertNotIn("S01", jobs[-1]["prompt"])
        evidence = result["S01"]["views"]["news"]["evidence"]
        for word in ("公表", "入手", "営業利益は30円", "未確認"):
            self.assertIn(word, evidence)
        self.assertIn("営業利益-25.00%", result["S01"]["views"]["fundamental"]["evidence"])
        with self.assertRaises(ValueError):
            parse(jobs[0], '{"verdict":"推薦","verdict":"非推薦"}')

    def test_zero_recommendations_or_bad_citation(self):
        def call(job):
            answer = json.loads(fixture(job))
            answer["verdict"] = "非推薦"
            if job["label"] == "S02":
                answer["source"] = "wrong"
            return json.dumps(answer)

        result = discuss(self.brief, call)
        self.assertEqual(result["S01"]["status"], "no_recommendation")
        self.assertEqual(result["S02"]["status"], "incomplete")
        self.assertFalse(any(r["debate"] for r in result.values()))

    def test_missing_rebuttal_only_holds_its_company(self):
        def call(job):
            return None if job["label"] == "S01" and job["role"] == "bear" else fixture(job)

        result = discuss(self.brief, call)
        self.assertEqual(result["S01"]["status"], "incomplete")
        self.assertNotIn("reply", result["S01"]["debate"])
        self.assertEqual(result["S02"]["status"], "debated")

    def test_resume_only_pending_and_reject_changed_inputs(self):
        def runner(model, prompt, schema):
            return dict(model=model, text=fixture(dict(schema=schema)), tokens=15, ms=1)

        with tempfile.TemporaryDirectory() as folder:
            def session(limit, brief=self.brief):
                return Session(Path(folder), brief, "test", {"seed": 1}, runner, limit)

            first = session(5)
            self.assertEqual(discuss(self.brief, first)["S01"]["status"], "incomplete")
            second = session(13)
            done = discuss(self.brief, second)
            self.assertEqual(sum(c["fresh"] for c in second.calls), 8)
            again = session(0)
            self.assertEqual(done, discuss(self.brief, again))
            self.assertTrue(all(not c["fresh"] for c in again.calls))
            with self.assertRaises(ValueError):
                session(0, self.old)

    def test_failure_is_recorded_and_never_retried(self):
        def runner(*args):
            raise RuntimeError("do not log this")

        with tempfile.TemporaryDirectory() as folder:
            for count in (1, 0):
                trial = Session(Path(folder), self.brief, "test", {"seed": 3}, runner, count)
                discuss(self.brief, trial)
                self.assertEqual(trial.calls[0]["status"], "failed")
                self.assertEqual(trial.calls[0]["fresh"], bool(count))
