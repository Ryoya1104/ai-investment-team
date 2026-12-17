from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_deliberation as trial
import team_exchange as ex
import team_history_trial
from tests.test_team_exchange import Script
from tests.test_team_history_trial import source


def sample():
    packet = next(iter(source()["packets"].values()))
    cases = ex.public_cases(packet["rows"], include_flat=True, defer_rebound=True)
    script, logs = Script(), []

    def call(role, job):
        logs.append(dict(actor=role, name=job["name"], request=digest(job)))
        return script(job)
    r = team_history_trial.examine(cases, call)
    record = dict(r, comparison=r["initial"], logs=logs)
    data = trial.prepare(cases, record, {}, r["dialogue"])
    return packet, record, data


def answer(actor, job):
    if job["name"] not in trial.ARMS:
        return Script()(job)
    row = (dict(評価="慎重", 根拠="T2") if job["name"] in trial.TREATMENT
           else dict(評価="追跡", 根拠="T1"))
    return json.dumps(dict(S01=row, 優先=ex.SKIP))


def invoke(model, job):
    return dict(text=answer(model, job), ms=3, input_tokens=4, output_tokens=1,
                cached_input_tokens=0, reported_model=model)


class DeliberationTest(unittest.TestCase):
    def setUp(self):
        self.packet, self.first, self.data = sample()
        self.day = self.packet["date"]
        self.packets = {self.day: trial.sample(self.day, self.packet, self.first, self.data, "filing")}

    def test_same_choices_and_isolated_debate(self):
        calls = {}

        def ask(actor, job):
            self.assertEqual(actor, "original")
            self.assertNotIn("NEVER_SEND", job["prompt"])
            self.assertNotIn(self.day, job["prompt"])
            self.assertNotIn("90120", job["prompt"])
            self.assertEqual(job["schema"]["properties"]["優先"]["enum"], [ex.SKIP])
            calls[job["name"]] = job
            return answer(actor, job)
        result = trial.study(self.data, ask)
        self.assertEqual(list(calls), list(trial.ARMS))
        original = next(r for r in self.first["logs"] if r["name"] == "lead")
        self.assertEqual(digest(dict(calls["repeat"], name="lead")), original["request"])
        self.assertEqual(calls["timing"]["prompt"].replace(trial.TIMING, ""), calls["repeat"]["prompt"])
        for a, b in zip(trial.CONTROL, trial.TREATMENT):
            self.assertEqual(calls[a]["schema"], calls[b]["schema"])
            self.assertEqual(calls[b]["prompt"].count(trial.TIMING), 1)
            left, right = [json.loads(calls[k]["prompt"].split("\n資料 ")[1].split("\n選択肢")[0]) for k in (a, b)]
            parts = right["S01"].pop("追加の議論")
            self.assertEqual(right, left)
            self.assertEqual(set(parts), set(left["S01"]["追加の質問"]))
            self.assertEqual(set(parts), set(result["rows"]["S01"]["issues"]))
        for order in (trial.CONTROL, trial.TREATMENT):
            first, again, reverse = [calls[k] for k in order]
            self.assertEqual(first["prompt"], again["prompt"])
            x, y = [item["schema"]["properties"]["S01"]["properties"] for item in (first, reverse)]
            for field in ("評価", "根拠"):
                self.assertEqual(x[field]["enum"][::-1], y[field]["enum"])
        self.assertTrue(result["rows"]["S01"]["評価"]["stable_change"])
        self.assertFalse(result["priority"]["stable_change"])
        self.assertEqual(trial.summary({"day": result})["stable_change"], 1)

    def test_guard_and_repeat(self):
        prior = deepcopy(self.first)
        next(x for x in prior["logs"] if x["name"] == "lead")["actor"] = "peer"
        with self.assertRaises(ValueError):
            trial.prepare(self.data["cases"], prior, {}, prior["dialogue"])
        changed = deepcopy(self.first)
        changed["comparison"]["lead"] = "S01"
        with self.assertRaises(ValueError):
            trial.prepare(self.data["cases"], changed, {}, changed["dialogue"])
        changes = dict.fromkeys(("original", *trial.ARMS), "A")
        changes.update(dialogue="B", dialogue_again="B")
        check = trial.contrast(changes)
        self.assertTrue(check["order"])
        self.assertFalse(check["stable_change"])
        changes.update(dialogue_reverse="B", questions_again="B")
        check = trial.contrast(changes)
        self.assertTrue(check["repeated"])
        self.assertFalse(check["stable_change"])
        self.assertEqual(check["paired"], [True, False, True])
        for row in [dict(評価="追跡", 根拠="T2"), dict(評価="慎重", 根拠="T1")]:
            bad = trial.study(self.data, lambda a, b: json.dumps(dict(S01=row, 優先=ex.SKIP)))
            self.assertEqual(bad["state"], "held")
        self.data["rounds"]["after"].clear()
        with self.assertRaises(ValueError):
            trial.study(self.data, answer)

    def test_save_limit_replay(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                trial.conduct(root, self.packets, {}, 9, invoke)
            part, n = trial.conduct(root, self.packets, {}, 2, invoke)
            self.assertEqual(n, 2)
            self.assertEqual(part[self.day]["state"], "held")
            results, n = trial.conduct(root, self.packets, {}, 6, invoke)
            self.assertEqual(n, 6)
            self.assertEqual(results[self.day]["state"], "complete")
            self.assertEqual(trial.conduct(root, self.packets, {}), (results, 0))
            with patch.object(trial, "inputs", return_value=(root, self.packets, {}, {})):
                args = ["--folder", tmp, "--input", "test.json", "--limit", "0"]
                self.assertEqual(trial.main([*args, "--inspect"]), 0)
                self.assertEqual(trial.main(args), 0)
            self.data["team"]["S01"]["強気"] = "T3"
            with self.assertRaises(ValueError):
                trial.conduct(root, self.packets, {})

    def test_new_dialogue_only_when_needed(self):
        data = dict(self.data, rounds=None)
        self.assertEqual(trial.needed(data), 13)
        self.assertEqual(trial.study(data, answer)["rounds"], self.data["rounds"])
        data = dict(self.data, rounds={}, topics={})
        self.assertEqual(trial.needed(data), 2)
        unchanged = trial.study(data, answer)
        self.assertEqual(set(unchanged["turns"]), {"original", "repeat", "timing"})
        self.assertIsNone(unchanged["rows"]["S01"]["評価"]["paired"])
        self.assertEqual(trial.needed({}), 0)

    def test_no_filing_notes_required_for_revised_version(self):
        after = dict(date=self.day, version=4, report=dict(rows=self.packet["rows"]))
        info = dict(source_sha256=digest(after))
        cmd = SimpleNamespace(input=Path("earlier"), revised=Path("revised"))
        plan = dict(model=trial.MODELS[0], settings={})
        with patch.object(trial.team_inputs, "load", return_value=after), \
                patch.object(trial.revised, "prepare", return_value=(plan, {}, info, self.data["cases"])), \
                patch.object(trial.revised, "study", return_value=(self.first, 0)):
            packets, settings, source = trial.live(cmd, Path("test"))
            self.assertEqual(packets[self.day][1]["topics"], self.data["topics"])
            self.assertIsNone(packets[self.day][1]["rounds"])
            self.assertEqual(source["date"], self.day)
