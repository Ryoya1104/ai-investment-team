from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_independent_dialogue as trial

DAY = "2026-11-02"


def fixture(claim="T1"):
    case = dict(signs=dict(T1=1, T2=-1, T3=1, B1=1, R1=1, R2=-1),
                missing=dict(fundamental="no_period", news="no_recent"), gate="passed", code="PRIVATE")
    prior = dict(強気=claim, 弱気=dict(主な反証="T2"), リスク=dict(確認="OTHER"))
    blind, shown = ["R1", "R2", "資料不足"], ["T2", "T2", "R1"]
    rows = {k: dict(title=trial.notes.material(case, k), covered=False) for k in set(blind+shown)}
    note = dict(forced=False, before=[dict(注目=k) for k in blind], after=[dict(注目=k) for k in shown], notes=rows)
    return dict(S01=case), dict(S01=prior), dict(S01=note)


def packet(root):
    cases, prior, notes = fixture()
    samples = {DAY: ({}, dict(cases=cases, prior=prior))}
    return trial.from_priority((root, samples, {}), {DAY: dict(state="complete")}, {DAY: notes})


def respond(job):
    index = 1 if job["name"] == "independent_after" else 0
    return json.dumps({k: {n: rule["enum"][index] for n, rule in row["properties"].items()}
                       for k, row in job["schema"]["properties"].items()})


def runner(model, job):
    return dict(text=respond(job), reported_model=model, ms=1, input_tokens=1, cached_input_tokens=0, output_tokens=1)


class IndependentTests(unittest.TestCase):
    def test_split_gaps_no_repeat(self):
        data = fixture()
        active, held = trial.select(*data)
        self.assertFalse(held)
        self.assertEqual(set(active), {"S01_R2", "S01_fundamental", "S01_news"})
        self.assertEqual(active["S01_news"]["fact"], "直近7暦日の対象開示なし")
        self.assertEqual(active["S01_fundamental"]["fact"], "前年同期の資料不足")
        data[2]["S01"]["notes"]["R2"]["covered"] = True
        self.assertNotIn("S01_R2", trial.select(*data)[0])

    def test_no_claim_or_other_sign_retained(self):
        active, held = trial.select(*fixture("留保"))
        self.assertFalse(active)
        self.assertEqual(held, {"S01_R2": "主張なし", "S01_資料不足": "主張なし"})
        data = fixture()
        record = data[2]["S01"]
        record["before"][1]["注目"] = "T3"
        record["notes"].pop("R2")
        record["notes"]["T3"] = dict(title=trial.notes.material(data[0]["S01"], "T3"), covered=False)
        self.assertEqual(trial.select(*data)[1], {"S01_T3": "対象外"})

    def test_inconsistent_claim_and_titles(self):
        for edit in ("claim", "title", "outside", "missing"):
            data = fixture()
            if edit == "claim":
                data[1]["S01"]["強気"] = "T2"
            elif edit == "title":
                data[2]["S01"]["notes"]["R2"]["title"] = "other"
            elif edit == "outside":
                data[2]["S01"]["forced"] = True
            else:
                data[2]["S01"]["before"].pop()
            with self.assertRaises(ValueError):
                trial.select(*data)

    def test_independent_records_and_limited_answer(self):
        data = fixture("B1")
        start = digest(data)
        subjects, _ = trial.select(*data)
        calls = {}

        def ask(role, job):
            calls[job["name"]] = (role, job)
            for marker in ["PRIVATE", "OTHER", "主な反証", DAY]:
                self.assertNotIn(marker, job["prompt"])
            return respond(job)
        result = trial.examine(subjects, ask)
        self.assertEqual(digest(data), start)
        for name, role in trial.STAGES.items():
            self.assertEqual(calls["independent_"+name][0], role)
        first, other, control, answer, after = [v[1] for v in calls.values()]
        for item in (first, control):
            self.assertEqual(dict(item, name=other["name"]), other)
        self.assertNotIn("反証側の検討", first["prompt"])
        self.assertIn("反証側の検討", answer["prompt"])
        self.assertIn("強気側の応答", after["prompt"])
        self.assertNotIn("当初側の検討", after["prompt"])
        for name, row in answer["schema"]["properties"].items():
            options = row["properties"]["応答"]["enum"]
            self.assertEqual(options, trial.RESPONSE+([trial.SUPPORT+"T3"] if name == "S01_R2" else []))
        self.assertEqual(result["rows"]["S01_R2"]["見方"],
                         dict(agree=True, stable=True, moved=True, still_different=True))
        rounds = result["rounds"]
        rounds["answer"]["S01_news"]["応答"] = trial.SUPPORT+"T3"
        with self.assertRaises(ValueError):
            trial.checked(subjects, rounds)

    def test_no_claim_needs_no_calls(self):
        cases, prior, reviews = fixture("留保")
        bundle = trial.from_priority((Path(), {DAY: ({}, dict(cases=cases, prior=prior))}, {}),
                                     {DAY: dict(state="complete")}, {DAY: reviews})
        results, n = trial.conduct(bundle)
        self.assertEqual(n, 0)
        self.assertEqual(trial.required(bundle[1]), 0)
        self.assertEqual(trial.summarize(bundle, results)["counts"], {"主張なし": 2})

    def test_bad_answer_or_timeout(self):
        active, _ = trial.select(*fixture())
        self.assertEqual(trial.examine(active, lambda *_: "{}"), dict(state="held", stopped_at="own"))
        with TemporaryDirectory() as folder:
            bundle = packet(Path(folder))

            def timeout(*args):
                raise TimeoutError
            for expected in (1, 0):
                result, n = trial.conduct(bundle, 5, timeout)
                self.assertEqual((result[DAY]["state"], n), ("held", expected))

    def test_resume_control_mismatch_and_entry(self):
        with TemporaryDirectory() as folder:
            bundle = packet(Path(folder))
            with self.assertRaises(ValueError):
                trial.conduct(bundle, 6, runner)
            rows, n = trial.conduct(bundle, 2, runner)
            self.assertEqual(n, 2)
            with self.assertRaises(ValueError):
                trial.summarize(bundle, rows)
            rows, n = trial.conduct(bundle, 3, runner)
            self.assertEqual((n, trial.conduct(bundle)), (3, (rows, 0)))
            counts = trial.summarize(bundle, rows)
            self.assertEqual(counts["counts"], dict(days=1, companies=1, raw=2, questions=3))
            self.assertEqual(counts["fields"]["見方"]["moved_on_stable"], 3)
            argv = ["--as-of", "2026-11-10", "--from-month", "2026-11-01", "--snapshot", "2026-11-12",
                    "--folder", folder, "--archive", folder, "--limit", "0"]
            with patch.object(trial, "prepare", return_value=bundle):
                self.assertEqual(trial.main(argv), 0)
                self.assertEqual(trial.main(argv+["--inspect"]), 0)
            bad = deepcopy(rows)
            bad[DAY]["rounds"]["control"]["S01_R2"]["見方"] = "主張と整合"
            with self.assertRaises(ValueError):
                trial.summarize(bundle, bad)
            bad[DAY]["rows"] = trial.checked(bundle[1][DAY][1], bad[DAY]["rounds"])
            self.assertEqual(trial.summarize(bundle, bad)["fields"]["見方"]["moved_on_stable"], 2)
