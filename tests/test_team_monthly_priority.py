from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_monthly_priority as study
from tests.test_team_deliberation import sample, answer


def fixture():
    packet, before, original = sample()
    logs = []

    def ask(role, job):
        logs.append(dict(name=job["name"], actor=role, request=digest(job), status="completed"))
        return answer(role, job)
    earlier = dict(study.debate.study(original, ask), logs=logs)
    name = packet["rows"]["S01"]
    review = {"S01": dict(code=name["code"], name=name["name"], screen=dict(status="passed", cost=123456),
                          calendar=dict(status="known", next="JANUARY"))}
    return original, before, earlier, review, packet


def group():
    original, _, _, review, packet = fixture()
    return study.subject(original, review, packet)


def sample_bundle(root, data):
    day = "2025-11-04"
    spec = dict(date=day, models=list(study.debate.MODELS), subjects=digest(data),
                initial="complete", instructions=digest(study.GUIDE))
    return root, {day: (spec, data)}, {}, dict(counts={"screens": {}}), None, None


def play(name, risk="追跡可"):
    if name == "risk":
        return json.dumps(dict(S01=dict(確認=risk, 注目="T2")))
    choice = "S01" if name in ("single", *study.debate.TREATMENT) else study.ex.SKIP
    return json.dumps(dict(S01=dict(評価="追跡", 根拠="T1"), 優先=choice))


class PriorityTests(unittest.TestCase):
    def test_only_gate_changes_and_judgements_stay_fixed(self):
        data, first, extra, revised, packet = fixture()
        before = digest((data, extra, first))
        study.check_original(data, first, extra)
        subjects = study.subject(data, revised, packet)
        jobs = {}

        def ask(actor, job):
            jobs[job["name"]] = actor, job
            return play(job["name"])
        report = study.examine(subjects, ask)
        self.assertEqual(digest((data, extra, first)), before)
        self.assertEqual(report["state"], "complete")
        self.assertEqual(len(jobs), 9)
        for key, (actor, job) in jobs.items():
            for banned in ("123456", "JANUARY", packet["date"], packet["rows"]["S01"]["name"]):
                self.assertNotIn(banned, job["prompt"])
            self.assertIn("仮条件内", job["prompt"])
            self.assertEqual(actor, "peer" if key == "risk" else "original")
            if key != "risk":
                self.assertEqual(job["schema"]["properties"]["優先"]["enum"], ["S01", "留保"])
        self.assertNotIn("リスク", jobs["single"][1]["prompt"].splitlines()[1])
        for baseline, amended in zip(study.debate.CONTROL, study.debate.TREATMENT):
            def row(key):
                return json.loads(jobs[key][1]["prompt"].splitlines()[1][3:])["S01"]
            full = row(amended)
            full.pop("追加の議論")
            self.assertEqual(full, row(baseline))
            self.assertEqual(full["リスク"], report["risks"]["S01"])
            self.assertEqual(jobs[baseline][1]["schema"], jobs[amended][1]["schema"])
            self.assertEqual(study.status(report, baseline), "declined")
            self.assertEqual(study.status(report, amended), "selected")

    def test_risk_excludes_company_and_skips_lead(self):
        data, _, _, check, packet = fixture()
        subjects = study.subject(data, check, packet)
        asked = []

        def actor(role, job):
            asked.append(job["name"])
            return play(job["name"], risk="要確認")
        report = study.examine(subjects, actor)
        self.assertEqual(asked, ["single", "risk"])
        self.assertEqual(study.status(report, "lead"), "no_options")
        self.assertEqual(study.status(report, "single"), "selected")
        check["S01"]["screen"]["status"] = "near_earnings"
        empty = study.subject(data, check, packet)
        self.assertFalse(empty)
        with TemporaryDirectory() as temp:
            bundle = sample_bundle(Path(temp), empty)
            out, fresh = study.conduct(bundle)
            self.assertEqual((fresh, study.summarize(bundle[1], out)["single"]), (0, {"screened": 1}))

    def test_integrity_and_incomplete(self):
        data, first, extra, revised, packet = fixture()
        for key in ("single", "risk"):
            edited = deepcopy(first)
            next(t for t in edited["logs"] if t["name"] == key)["request"] = "other"
            with self.assertRaises(ValueError):
                study.check_original(data, edited, extra)
        revised["S01"]["calendar"]["status"] = "empty"
        with self.assertRaises(ValueError):
            study.subject(data, revised, packet)
        with self.assertRaises(ValueError):
            study.subject(data, {}, packet)
        result = study.examine(group(), lambda role, job: "{}" if job["name"] == "risk" else play(job["name"]))
        self.assertEqual(result, dict(state="held", stopped_at="risk"))
        with self.assertRaises(ValueError):
            study.status(result, "lead")

    def test_replay_and_limit(self):
        with TemporaryDirectory() as temp:
            bundle = sample_bundle(Path(temp), group())

            def runner(model, job):
                return dict(text=play(job["name"]), reported_model=model,
                            ms=3, input_tokens=1, cached_input_tokens=0, output_tokens=1)
            limit = study.required(bundle[1])
            with self.assertRaises(ValueError):
                study.conduct(bundle, limit+1, runner)
            held, n = study.conduct(bundle, 4, runner)
            self.assertEqual((next(iter(held.values()))["state"], n), ("held", 4))
            done, n = study.conduct(bundle, 5, runner)
            self.assertEqual((done, 0), study.conduct(bundle))
            self.assertEqual(n, 5)
            self.assertEqual(study.summarize(bundle[1], done)["lead"], dict(declined=1))
            with patch.object(study, "prepare", return_value=bundle):
                args = ["--limit", "0", "--as-of", "2026-11-30", "--from-month", "2026-01-01",
                        "--snapshot", "2026-11-30", "--folder", temp, "--archive", temp]
                self.assertEqual(study.main(args+["--inspect"]), 0)
                self.assertEqual(study.main(args), 0)
            next(iter(done.values()))["turns"].pop("dialogue_reverse")
            with self.assertRaises(ValueError):
                study.summarize(bundle[1], done)

    def test_no_evaluation_for_ineligible_and_no_priority_for_caution(self):
        data = group()
        data["topics"] = data["rounds"] = {}
        done = study.examine(data, lambda role, job: play(job["name"]))
        self.assertEqual(study.status(done, "questions"), "no_topics")
        invalid = json.dumps(dict(S01=dict(評価="慎重", 根拠="T2"), 優先="S01"))

        def bad_answer(role, job):
            return invalid if job["name"] == "lead" else play(job["name"])
        self.assertEqual(study.examine(data, bad_answer), dict(state="held", stopped_at="lead"))

    def test_lost_answer_is_not_retried(self):
        with TemporaryDirectory() as temp:
            bundle = sample_bundle(Path(temp), group())
            n = 0

            def runner(model, job):
                nonlocal n
                n += 1
                raise TimeoutError
            for expected in (1, 0):
                held, fresh = study.conduct(bundle, 9, runner)
                self.assertEqual(fresh, expected)
                self.assertEqual(next(iter(held.values()))["stop_reason"], "unavailable")
            self.assertEqual(n, 1)
