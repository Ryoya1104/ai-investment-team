from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from swing.forward import digest
import team_anchor_dialogue as test
from tests.test_team_anchor import case


def records():
    row = test.anchor.observe(*case())
    return {row["date"]: dict(row, checksum=digest(row))}


class DialogueTest(unittest.TestCase):
    def test_limits_of_partial_information(self):
        x = dict(original=[1, 0, 1], latest=-1)
        first = test.expected(x, "latest")
        self.assertEqual(first["当初高値との比較"], "資料不足")
        self.assertEqual(first["経過"], test.PATHS[4])
        self.assertEqual(test.expected(x, "both")["経過"], test.PATHS[3])
        self.assertEqual(test.expected(x, "path")["経過"], test.PATHS[1])
        y = dict(original=[1, 1], latest=1)
        self.assertEqual(test.expected(y, "latest")["当初高値との比較"], "上回る")
        self.assertEqual(test.expected(y, "latest")["経過"], test.PATHS[3])
        self.assertEqual(test.expected(y, "path")["経過"], test.PATHS[0])
        s = dict(original=[0], latest=-1)
        self.assertEqual(test.expected(s, "both")["経過"], test.PATHS[2])
        self.assertEqual(list(test.panels({"Q01": s})), ["latest", "both"])
        y.update(original=[1])
        self.assertEqual(test.expected(y, "latest")["経過"], test.PATHS[0])
        false = dict(first, 経過=test.PATHS[0])
        self.assertEqual(test.mark(first, false)["unsupported"], ["経過"])

    def test_no_cross_disclosure_or_different_repetition(self):
        data = test.examples(records())
        self.assertEqual(len(data), 1)
        for condition, panel in test.panels(data).items():
            last = {}
            prompts = {}
            for action in test.STEPS:
                job = test.request(panel, condition, "base", action, last)
                text = prompts[action] = job["prompt"]
                self.assertNotIn(data["Q01"]["day"], text)
                self.assertNotIn("S01", text)
                self.assertNotIn("12340", text)
                self.assertNotIn("expected", text)
                self.assertEqual("最終日より前の各日" in text, condition == "path")
                self.assertEqual("最終日の終値と当初高値" in text, condition != "latest")
                self.assertEqual("相手の見方" in text, action in ("challenge", "answer"))
                last[action] = {"Q01": action}
            self.assertEqual(prompts["repeat"], prompts["bull"])
            self.assertIn("bull", prompts["challenge"])
            self.assertIn("challenge", prompts["answer"])
            self.assertNotIn("bear", prompts["answer"])

    def test_changes_after_opponent_and_unavailable_answer(self):
        data = test.examples(records())
        trace = []
        def answer(actor, job):
            condition, order, step = job["name"].split("_")
            self.assertEqual(test.ACTOR[step], actor)
            trace.append(job["name"])
            result = test.expected(data["Q01"], condition)
            if step == "bull" and order == "base":
                result["経過"] = test.PATHS[0]
            if step == "challenge" and order == "reverse":
                result["経過"] = test.PATHS[2]
            return json.dumps({"Q01": result})
        report = test.study(data, answer)
        self.assertEqual(len(set(trace)), test.MAXIMUM)
        self.assertEqual(report["groups"]["latest"]["summary"]["bull"]["unsupported"], 1)
        for group in report["groups"].values():
            stats = group["summary"]
            self.assertEqual(stats["bull_answer"]["fixed"], 1)
            self.assertEqual(stats["bull_repeat"]["fixed"], 1)
            self.assertEqual(stats["bull_answer"]["only_after"], 0)
            self.assertEqual(stats["bear_challenge"]["broken"], 1)
        self.assertEqual(test.study(data, lambda *args: "{}")["state"], "held")
        self.assertEqual(test.study({}, None)["state"], "not_applicable")

    def test_resume_and_integrity(self):
        values = records()
        calls = []
        def answer(model, job):
            calls.append(model)
            rows = {k: {v: x["enum"][0] for v, x in field["properties"].items()}
                    for k, field in job["schema"]["properties"].items()}
            return dict(text=json.dumps(rows), ms=1, input_tokens=2, output_tokens=1,
                        cached_input_tokens=0, reported_model=model)
        with TemporaryDirectory() as tmp:
            args = Path(tmp), values, {}
            held, n = test.conduct(*args, 3, answer)
            self.assertEqual((n, held["state"]), (3, "held"))
            done, left = test.conduct(*args, test.MAXIMUM, answer)
            self.assertEqual((left, done["state"]), (27, "complete"))
            self.assertEqual(test.conduct(*args), (done, 0))
            self.assertEqual(len(calls), 30)
            bad = deepcopy(values)
            bad[next(iter(bad))]["date"] = "2026-01-01"
            with self.assertRaises(ValueError):
                test.conduct(Path(tmp), bad, {}, 2, answer)
            with self.assertRaises(ValueError):
                test.conduct(*args, test.MAXIMUM+1, answer)
            with self.assertRaises(ValueError):
                test.conduct(Path(tmp), values, dict(edited=True), 3, answer)
