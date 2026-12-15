import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from weekly_hypotheses import DAY, STATES, check, choices, parse, problem, run


def respond(model, prompt):
    data = dict(action="base", hypothesis="変更の根拠が足りない", falsifier="案が損益差と下落率で優れた場合")
    return dict(model=model, text=json.dumps(data), tokens=33, ms=9)


class HypothesisTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.args = self.out, "fixture", "v1"
        self.runner = Mock(side_effect=respond)

    def test_five_distinct_synthetic_states_with_limited_choices(self):
        self.assertEqual(len(STATES), 5)
        self.assertEqual(len({problem(k)["prompt_hash"] for k in STATES}), 5)
        self.assertEqual(choices("loss"), ["base", "pause"])
        self.assertEqual(choices("miss"), ["base", "rank"])
        self.assertEqual(choices("loss_miss"), ["base", "pause", "rank", "both"])
        for key in STATES:
            task = problem(key)
            self.assertEqual(task["schema"]["properties"]["action"]["enum"], choices(key))
            self.assertNotIn("http", task["task"]["prompt"])
            self.assertNotIn(DAY, task["task"]["prompt"])

    def test_reuse_does_not_issue_more_calls(self):
        one = run(*self.args, self.runner)
        self.assertEqual((one["started"], one["valid"]), (1, 1))
        more = run(*self.args, self.runner, limit=5)
        self.assertEqual((more["valid"], more["tokens"], more["ms"]), (5, 165, 45))
        self.assertEqual(check(self.out), more)
        self.assertEqual(run(*self.args, self.runner), more)
        with self.assertRaises(ValueError):
            run(self.out, "other-model", "v1", self.runner)
        with self.assertRaises(ValueError):
            run(*self.args, self.runner, limit=0)
        self.assertEqual(self.runner.call_count, 5)

    def test_no_silent_replacement_or_arbitrary_action(self):
        obj = dict(action="pause", hypothesis="仮説", falsifier="反証")
        self.assertEqual(parse("loss", json.dumps(obj) + " [end of text]"), obj)
        for bad in (dict(obj, action="rank"), dict(obj, action="sell"), dict(obj, command=True),
                    dict(obj, falsifier="仮説"), dict(obj, hypothesis=" "), dict(obj, action=[])):
            with self.assertRaises(ValueError):
                parse("loss", json.dumps(bad))
        invalid = Mock(return_value=dict(respond("fixture", ""), text="{}"))
        run(*self.args, invalid)
        result = run(*self.args, self.runner, limit=5)
        self.assertEqual(result["rows"]["loss"]["status"], "invalid")
        self.assertEqual((result["valid"], self.runner.call_count), (4, 4))

    def test_edited_or_wrong_model_response_prevents_more_calls(self):
        with self.assertRaises(ValueError):
            run(*self.args, Mock(return_value=respond("other", "")))
        with self.assertRaises(ValueError):
            run(*self.args, self.runner)
        self.runner.assert_not_called()
        path = next((self.out / "responses").glob("*/*.json"))
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["response"]["model"] = "fixture"
        path.write_text(json.dumps(saved), encoding="utf-8")
        with self.assertRaises(ValueError):
            check(self.out)
