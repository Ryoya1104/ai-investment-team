from copy import deepcopy
import json
import unittest

from swing.forward import digest
import team_reply_questions as trial
from tests.test_team_first_reply import match, inspect


def fixture():
    data, result, proof = match()
    data["cases"]["S01"]["signs"]["T3"] = 1
    result["topics"]["S01"]["論点"].pop("T3")
    return data, inspect(data, result, proof)["rows"]


def run():
    tasks = {}
    data, rows = fixture()
    subjects = trial.panel(data, rows)

    def simulate(role, job):
        stage = job["name"]
        tasks[role, stage] = deepcopy(job)
        opts = job["schema"]["properties"]["S01"]["properties"]
        values = {k: v["enum"][0] for k, v in opts.items()}
        if stage in ("alone", "repeat", "reverse"):
            values["相手への問い"] = list(trial.QUESTIONS)[0 if role == "original" else 1]
        values["見方"] = trial.WEIGH[1 if stage == "exchange" and role == "peer" else 0]
        return json.dumps({"S01": values})

    result = trial.study(subjects, simulate)
    return tasks, subjects, result


def prompt(task):
    return json.loads(task["prompt"].split("\n資料 ")[1].split("\n")[0])["S01"]


class ReplyQuestionTests(unittest.TestCase):
    def test_remove_implied_not_other_candidates(self):
        tasks, subjects, result = run()
        self.assertEqual(result["state"], "complete")
        self.assertEqual(set(subjects["S01"]["反論候補"]), {"T3"})
        self.assertEqual(len(tasks), trial.LIMIT)
        for job in tasks.values():
            for token in ("T1", "試験会社", "12340", "2026-", "リスク", "追加根拠"):
                self.assertNotIn(token, job["prompt"])
        original = tasks["original", "alone"]
        self.assertEqual(original, dict(tasks["original", "repeat"], name="alone"))
        rev = tasks["original", "reverse"]
        self.assertEqual(prompt(original), prompt(rev))
        for key, field in original["schema"]["properties"]["S01"]["properties"].items():
            self.assertEqual(field["enum"][::-1], rev["schema"]["properties"]["S01"]["properties"][key]["enum"])

    def test_opponents_question_and_answer_are_paired(self):
        tasks, subjects, result = run()
        steps = result["rounds"]
        for actor, other in (("original", "peer"), ("peer", "original")):
            start = prompt(tasks[actor, "alone"])
            self.assertEqual(start, subjects["S01"])
            middle = prompt(tasks[actor, "answer"])
            self.assertEqual(middle["相手からの問い"], steps["alone"][other]["S01"]["相手への問い"])
            self.assertNotIn("自分の問いに対する相手の回答", middle)
            before = prompt(tasks[actor, "self"])
            after = prompt(tasks[actor, "exchange"])
            reply = after.pop("自分の問いに対する相手の回答")
            self.assertEqual(reply, steps["answer"][other]["S01"]["問いへの回答"])
            self.assertEqual(before, after)
            self.assertEqual(before["自分の回答"], steps["answer"][actor]["S01"])
        self.assertEqual(result["counts"]["only_exchange"], 1)
        self.assertEqual(result["counts"]["positions"], 2)
        self.assertEqual(result["counts"]["repeat"], 0)

    def test_no_support_no_imaginary_question(self):
        data, result, proof = match()
        subjects = trial.panel(data, inspect(data, result, proof)["rows"])
        job = trial.job(subjects, "alone", "original", {})
        self.assertEqual(subjects["S01"]["反論候補"], {})
        fields = job["schema"]["properties"]["S01"]["properties"]
        self.assertFalse(any(item.startswith(trial.DEFEND) for item in fields["見方"]["enum"]))
        self.assertNotIn(list(trial.QUESTIONS)[-1], fields["相手への問い"]["enum"])
        self.assertEqual(trial.study(subjects, lambda *_: "{}")["state"], "held")
        with self.assertRaises(ValueError):
            trial.job({}, "alone", "original", {})

    def test_wrong_topic_or_answer(self):
        data, entry = fixture()
        entry["S01"]["choices"].remove("T3")
        with self.assertRaises(ValueError):
            trial.panel(data, entry)
        tasks, subjects, result = run()
        original = digest(subjects)
        result["rounds"]["answer"]["peer"]["S01"]["問いへの回答"] = "異なる質問への答え"
        with self.assertRaises(ValueError):
            trial.job(subjects, "exchange", "original", result["rounds"])
        self.assertEqual(original, digest(subjects))

    def test_day_without_main_objection(self):
        spec = dict(date="2026-02-02", initial="complete", subjects=digest({}),
                    instructions=digest(trial.GUIDE), models=list(trial.first.check.debate.MODELS))
        bundle = None, {}, {spec["date"]: (spec, {})}, dict(date=spec["date"])
        result, n = trial.conduct(bundle)
        self.assertEqual((result["state"], n), ("not_applicable", 0))
        with self.assertRaises(ValueError):
            trial.conduct(bundle, 1, lambda *_: "{}")
