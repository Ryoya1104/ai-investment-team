from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_statement_dialogue as study
from tests.test_team_partial_finance import CODE, DAY, details


def records():
    row = details(dict(OP="-77"), dict(OP="-10", ChgByASRev="true"))
    cases = dict(S01=dict(signs=dict(T1=1, T2=-1, T3=1), gate="passed",
                          missing=dict(fundamental="growth_unavailable", news="no_recent")))
    prior = dict(S01=dict(強気="T1", 弱気=dict(主な反証="T2"), 単独="BEFORE"))
    checks = dict(S01=dict(code=CODE, name="COMPANY", screen=dict(status="passed")))
    return dict(cases=cases, prior=prior), dict(S01=row), checks


def bundle(root):
    data, rows, checks = records()
    raw = dict(date=DAY, plan=study.finance.PLAN, daily={DAY: rows})
    evidence = dict(raw, checksum=digest(raw))
    query = root, {DAY: ({}, data)}, {}, dict(daily={DAY: checks}), dict(date=DAY), {}
    return study.from_priority(query, {DAY: dict(state="complete")}, evidence)


def reply(job):
    if "added" in job["name"]:
        answer = dict(主な材料="営業損益", 次の確認="営業損益の推移", 業績面="強弱が混在", 仮説全体="慎重")
    else:
        answer = dict(主な材料="比較の不足", 次の確認="元の主張", 業績面="判断保留", 仮説全体="判断保留")
    if job["name"].endswith("_reply"):
        answer.pop("業績面")
        answer.pop("仮説全体")
        answer["応答"] = "判断保留"
    return json.dumps(dict(S01=answer))


def runner(model, job):
    return dict(text=reply(job), reported_model=model, ms=2, input_tokens=1, cached_input_tokens=0, output_tokens=1)


class StatementDialogueTests(unittest.TestCase):
    def test_only_permitted_material_and_same_questions(self):
        rows, _ = study.target(*records())
        calls = {}

        def ask(role, job):
            calls[job["name"]] = role, job
            return reply(job)
        result = study.examine(rows, ask)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(len(calls), 10)
        for part, role in study.PARTS.items():
            left, right = [calls[study.job_name(arm, part)] for arm in study.ARMS]
            self.assertEqual(left[0], right[0])
            self.assertEqual(left[0], role)
            self.assertEqual(left[1]["schema"], right[1]["schema"])
            prompts = [j[1]["prompt"].splitlines() for j in (left, right)]
            self.assertEqual(prompts[0][0], prompts[1][0])
            first, extra = [json.loads(p[1][3:]) for p in prompts]
            items = extra["会社"]["S01"].pop("業績の補足")
            self.assertEqual(first["会社"], extra["会社"])
            self.assertEqual(items["OP"], "営業赤字が縮小")
            if part in study.PROBES:
                self.assertEqual(first.keys(), {"会社"})
            for p in prompts:
                for marker in [CODE, DAY, "BEFORE", "COMPANY", "-77", "主な反証", "後日の値動き"]:
                    self.assertNotIn(marker, p[1])
        for arm in study.ARMS:
            first, again, reverse = [calls[study.job_name(arm, stage)][1] for stage in study.PROBES]
            self.assertEqual(first, dict(again, name=first["name"]))
            self.assertEqual(first["prompt"].splitlines()[1], reverse["prompt"].splitlines()[1])
            for key, option in first["schema"]["properties"]["S01"]["properties"].items():
                other = reverse["schema"]["properties"]["S01"]["properties"][key]
                self.assertEqual(option["enum"], other["enum"][::-1])

    def test_held_and_invalid_subject(self):
        data, info, checks = records()
        data["prior"]["S01"]["強気"] = "留保"
        self.assertEqual(study.target(data, info, checks), ({}, {"S01": "主張なし"}))
        checks["S01"]["screen"]["status"] = "near_earnings"
        self.assertEqual(study.target({}, info, checks), ({}, {"S01": "仮条件外"}))
        for edit in ("code", "claim", "missing"):
            data, info, checks = records()
            if edit == "code":
                info["S01"]["code"] = "00000"
            elif edit == "claim":
                data["prior"]["S01"]["強気"] = "T2"
            else:
                data["cases"]["S01"]["missing"] = {}
            with self.assertRaises(ValueError):
                study.target(data, info, checks)

    def test_changed_options_and_unsupported_material(self):
        rows, _ = study.target(*records())
        def bad(role, job):
            return reply(dict(job, name="statement_added_first"))
        self.assertEqual(study.examine(rows, bad)["unsupported"], ["S01"])
        self.assertEqual(study.examine(rows, lambda *_: "{}")["state"], "held")
        r = study.examine(rows, lambda role, j: reply(j))
        self.assertTrue(r["rows"]["S01"]["仮説全体"]["moved"])
        r["rounds"]["added"]["reverse"]["S01"]["仮説全体"] = "追跡"
        compared = study.analyze(rows, r["rounds"])["S01"]["仮説全体"]
        self.assertTrue(compared["varied"])
        self.assertFalse(compared["moved"])
        r["rounds"]["initial"]["after"]["S01"]["主な材料"] = "会計上の注記"
        with self.assertRaises(ValueError):
            study.analyze(rows, r["rounds"])

    def test_recorded_failure_is_not_retried(self):
        with TemporaryDirectory() as root:
            session = bundle(Path(root))

            def fail(*_):
                raise TimeoutError
            for wanted in (1, 0):
                rows, n = study.conduct(session, 10, fail)
                self.assertEqual((n, rows[DAY]["state"]), (wanted, "held"))

    def test_interrupted_then_complete(self):
        with TemporaryDirectory() as root:
            session = bundle(Path(root))
            self.assertEqual(study.required(session[1]), 10)
            with self.assertRaises(ValueError):
                study.conduct(session, 11, runner)
            partial, n = study.conduct(session, 3, runner)
            self.assertEqual(n, 3)
            with self.assertRaises(ValueError):
                study.summarize(session, partial)
            complete, n = study.conduct(session, 7, runner)
            self.assertEqual(n, 7)
            self.assertEqual(study.conduct(session), (complete, 0))
            totals = study.summarize(session, complete)
            self.assertEqual(totals["fields"]["次の確認"]["moved"], 1)
            modified = deepcopy(complete)
            modified[DAY]["rows"]["S01"]["業績面"]["moved"] = False
            with self.assertRaises(ValueError):
                study.summarize(session, modified)
            argv = ["--as-of", DAY, "--from-month", "2026-02-01", "--snapshot", "2026-11-12",
                    "--folder", root, "--archive", root, "--limit", "0"]
            with patch.object(study, "prepare", return_value=session), redirect_stdout(StringIO()):
                self.assertEqual(study.main(argv), 0)
                self.assertEqual(study.main(argv+["--inspect"]), 0)
