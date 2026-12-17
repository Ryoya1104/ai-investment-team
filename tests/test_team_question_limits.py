from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import team_question_limits as trial
from tests.test_team_reply_questions import run


def duplicate():
    _, subjects, base = run()
    for stage in trial.first.STAGES[:3]:
        row = base["rounds"][stage]
        row["peer"]["S01"]["相手への問い"] = row["original"]["S01"]["相手への問い"]
    return subjects, base


def sample():
    subjects, base = duplicate()
    return trial.panel(subjects, base, {}, dict(state="not_applicable"))[0]


def prompt(task):
    return json.loads(task["prompt"].split("\n資料 ")[1].split("\n")[0])


class LimitedQuestionsTests(unittest.TestCase):
    def test_use_same_question_only_and_measure_instability(self):
        _, subjects, base = run()
        records, flags = trial.panel(subjects, base, {}, dict(state="not_applicable"))
        self.assertFalse(records)
        self.assertFalse(flags["S01"]["selected"])
        subjects, base = duplicate()
        later = deepcopy(base)
        later["rounds"]["repeat"]["peer"]["S01"]["相手への問い"] = list(trial.first.QUESTIONS)[1]
        more = deepcopy(subjects)
        more["S01"]["当日についての補足"] = {"実測": "上昇"}
        records, flags = trial.panel(subjects, base, more, later)
        self.assertEqual(flags["S01"], dict(selected=True, stable=True, context=False))
        self.assertIn("当初に突破した高値", records["S01"]["仮定"]["A"])
        self.assertNotIn("当日についての補足", subjects["S01"])
        more["S01"]["主張"] = {"T2": "違う"}
        with self.assertRaises(ValueError):
            trial.panel(subjects, base, more, later)
        self.assertEqual(trial.panel({}, dict(state="not_applicable"), {}, {})[0], {})

    def test_single_hypothesis_order_own_and_partner(self):
        cases = sample()
        cases["S02"] = deepcopy(cases["S01"])
        tasks = {}

        def call(actor, task):
            stage = task["name"]
            tasks[stage, actor] = task
            values = {}
            for lab in cases:
                for key in trial.CASES:
                    item = trial.identity(lab, key)
                    answer = dict(直接の確認=trial.CASES[key],
                                  記載なし="弱点の指標" if key == "A" else "主張の指標",
                                  見方と理由=trial.VIEWS[0 if actor == "original" else 1], 次の確認=trial.first.NEXT[0])
                    if stage == "exchange" and item == "S01_X":
                        answer["記載なし"] = "なし"
                    values[item] = answer
            return json.dumps(values)

        result = trial.study(cases, call)
        self.assertEqual(len(tasks), 8)
        self.assertEqual(result["counts"]["conditions"], 8)
        self.assertEqual(result["counts"]["lost"], 2)
        self.assertEqual(result["counts"]["stable_facts"], 6)
        self.assertNotEqual(trial.identity("S01", "A")[-1], trial.identity("S02", "A")[-1])
        for actor, other in (("original", "peer"), ("peer", "original")):
            a, b, c, d = [tasks[stage, actor] for stage in trial.STAGES]
            self.assertEqual(prompt(a), prompt(b))
            for field, choice in a["schema"]["properties"]["S01_X"]["properties"].items():
                self.assertEqual(choice["enum"][::-1], b["schema"]["properties"]["S01_X"]["properties"][field]["enum"])
            for k, row in prompt(a).items():
                self.assertNotIn("仮定", row)
                self.assertNotIn("自分の回答", row)
                self.assertEqual(prompt(c)[k], dict(row, 自分の回答=result["rounds"]["alone"][actor][k]))
                self.assertEqual(prompt(d)[k], dict(prompt(c)[k], 相手の回答=result["rounds"]["alone"][other][k]))
            for t in (a, b, c, d):
                for word in ("銘柄名", "試験会社", "2026-", "12340", "翌日結果"):
                    self.assertNotIn(word, t["prompt"])

    def test_incomplete_or_forced_exchange(self):
        result = trial.study(sample(), lambda role, task: "{}")
        self.assertEqual(result["state"], "held")
        self.assertEqual(result["stopped_at"], "alone")
        with self.assertRaises(ValueError):
            trial.conduct((None, None, {"a": ({}, {})}, {"date": "a"}, {}, {}), 1)
        for key in trial.CASES:
            self.assertFalse(trial.correct(key, dict(直接の確認="両方", 記載なし="なし")))

    def test_inspect_cannot_submit(self):
        bundle = (None, None, {"a": ({}, sample())}, dict(date="a", mode="live"), None, None)
        with patch.object(trial, "prepare", return_value=bundle), patch.object(trial, "conduct") as calls:
            argv = ["--input", "a", "--folder", "samples", "--limit", "0", "--inspect"]
            self.assertEqual(trial.main(argv), 0)
            calls.assert_not_called()
