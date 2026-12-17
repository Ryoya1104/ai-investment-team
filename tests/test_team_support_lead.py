from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_support_lead as lead
from tests.test_team_support_trial import fixture, simulated


def answer(job, corrected=False):
    entries = job["schema"]["properties"]
    row = dict(評価="慎重", 根拠="T2") if corrected else dict(評価="追跡", 根拠="B1")
    return json.dumps(dict({k: row for k in entries if k != "優先"}, 優先="留保"))


def example(two=False):
    inputs, basic, saved, logs = fixture()
    inputs["cases"]["S01"].update(missing={}, gate="outside_budget")
    inputs["team"]["S01"]["リスク"] = dict(確認="追跡可")
    if two:
        for key in ("cases", "team", "topics"):
            inputs[key]["S02"] = deepcopy(inputs[key]["S01"])
        inputs["initial"]["rows"]["S02"] = deepcopy(inputs["initial"]["rows"]["S01"])
        for group in inputs["rounds"].values():
            group.update({k.replace("S01", "S02"): deepcopy(v) for k, v in group.items()})
        saved["companies"]["S02"] = dict(high=True)
        saved["items"].append(dict(saved["items"][0], label="S02"))
        for entry, job in zip(logs, (lead.study.strong(inputs, "response"), lead.study.weak(inputs, "after", {}))):
            entry["request"] = digest(job)

    subject = lead.study.subject(inputs, basic, saved, logs)
    result = lead.study.study(subject, simulated)
    original, old = [], {}

    def run(actor, job):
        original.append(dict(actor=actor, name=job["name"], request=digest(job), status="completed"))
        old[job["name"]] = job
        return answer(job)
    previous = dict(lead.debate.study(inputs, run), logs=original)
    return inputs, previous, subject, result, old


def sample(root, group):
    day = "2026-12-02"
    spec = dict(date=day, subjects=digest(group), instructions=digest(lead.GUIDE), initial="complete",
                models=list(lead.debate.MODELS))
    return root, {}, {day: (spec, group)}, {"mode": "filing"}, {}


class LeadChecks(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_each_company_in_isolation(self):
        args = example(True)
        group = lead.group_for(*args[:4])
        self.assertEqual(set(group["variants"]), {"S01", "S02"})
        bundle = sample(self.root, group)
        self.assertEqual(lead.required(bundle[2]), 6)
        original = digest(args)
        tested = []

        def ask(model, job):
            label, stage, arm = job["name"].split("_", 2)
            self.assertEqual(model, lead.debate.MODELS[0])
            self.assertEqual(stage, "filtered")
            before = args[-1][arm]
            self.assertEqual(before["schema"], job["schema"])
            self.assertIn(lead.debate.TIMING, job["prompt"])
            raw_before = before["prompt"].splitlines()[1][3:]
            rows = json.loads(raw_before)
            pair = rows[label]["追加の議論"]["T2"]
            pair["強気の応答"] = {"応答": lead.study.talk.ADMIT}
            pair["応答を受けた乙"]["影響"] = "仮説を弱める"
            edited = json.dumps(rows, separators=(",", ":"), ensure_ascii=False)
            self.assertEqual(before["prompt"].replace(raw_before, edited), job["prompt"])
            tested.append(job["name"])
            return dict(text=answer(job, True), ms=1, input_tokens=1, output_tokens=1,
                        cached_input_tokens=0, reported_model=None)
        first, n = lead.conduct(bundle, 2, ask)
        self.assertEqual((next(iter(first.values()))["state"], n), ("held", 2))
        done, added = lead.conduct(bundle, 4, ask)
        self.assertEqual((added, len(set(tested))), (4, 6))
        self.assertEqual(lead.conduct(bundle), (done, 0))
        self.assertEqual(digest(args), original)
        metrics = lead.summarize(bundle[2], done)
        self.assertEqual(metrics["target_評価_changed"], 2)
        self.assertEqual(metrics["other_評価_changed"], 2)
        self.assertEqual(metrics["priority_same"], 2)
        with patch.object(lead, "prepare", return_value=bundle):
            argv = ["--input", "sample", "--folder", str(self.root), "--limit", "0"]
            self.assertEqual(lead.main(argv+["--inspect"]), 0)
            self.assertEqual(lead.main(argv), 0)

    def test_different_interpretation_and_source(self):
        original, previous, data, tested, _ = example()
        tested["reviews"]["reversed"]["S01_T2"]["関連"] = "直接の論点"
        group = lead.group_for(original, previous, data, tested)
        self.assertEqual(set(group["variants"]["S01"]), {"filtered", "reverse"})
        self.assertEqual(lead.required(sample(self.root, group)[2]), 6)
        with self.assertRaises(ValueError):
            lead.conduct(sample(self.root, group), 7, answer)
        invalid = lead.examine(group, lambda role, job: "{}")
        self.assertEqual(invalid["state"], "held")
        self.assertEqual(lead.group_for(original, previous, data, dict(state="partial")), {})
        previous["logs"][-1]["request"] = "other"
        with self.assertRaises(ValueError):
            lead.group_for(original, previous, data, tested)

    def test_unstable_groups(self):
        repeated = dict(zip(lead.ARMS, (1, 1, 1)))
        split = dict(zip(lead.ARMS, (1, 1, 0)))
        opposite = dict(zip(lead.ARMS, (0, 0, 0)))
        self.assertEqual(lead.compare(split, {"a": repeated}, int), "before_varies")
        self.assertEqual(lead.compare(repeated, {"a": split}, int), "after_varies")
        self.assertEqual(lead.compare(repeated, {"a": repeated, "b": opposite}, int), "edits_differ")
        self.assertEqual(lead.compare(repeated, {"a": repeated}, int), "same")

    def test_skip_unconfirmed_and_wrong_company(self):
        root = self.root
        bundle = sample(root, {})
        result, n = lead.conduct(bundle)
        self.assertEqual((n, lead.summarize(bundle[2], result)), (0, {}))
        args = example(True)
        group = lead.group_for(*args[:4])
        group["variants"]["S01"] = group["variants"]["S02"]
        with self.assertRaises(ValueError):
            lead.revised(group, "S01", "filtered")

    def test_multiple_topics_and_missing_interpretation(self):
        a = example()
        _, _, data, result, _ = a
        data["duplicates"].append("S01_T3")
        data["rounds"]["response"]["S01_T3"]["応答"] = lead.study.DUPLICATE
        changes = lead.options(data, result)
        self.assertEqual(set(changes["S01"]["filtered"]), {"S01_T2", "S01_T3"})
        before = deepcopy(data["rounds"])
        group = dict(variants=changes, rounds=data["rounds"])
        corrected = lead.revised(group, "S01", "filtered")
        for key in data["duplicates"]:
            self.assertEqual(corrected["response"][key]["応答"], lead.study.talk.ADMIT)
            self.assertEqual(corrected["after"][key]["影響"], "仮説を弱める")
        self.assertEqual(before, group["rounds"])
        changes["S01"]["filtered"]["S01_T3"]["after"].pop("関連")
        with self.assertRaises(ValueError):
            lead.revised(group, "S01", "filtered")
