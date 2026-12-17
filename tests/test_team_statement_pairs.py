from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_statement_pairs as study
from tests.test_team_partial_finance import source
from tests.test_team_statement_dialogue import records, DAY, reply as respond


def group():
    first = study.trial.target(*records())[0]
    calls = []

    def runner(actor, job):
        calls.append(dict(actor=actor, name=job["name"], status="completed", request=digest(job)))
        row = json.loads(respond(job))
        if job["name"].startswith("statement_added") and "業績面" in row["S01"]:
            row["S01"]["業績面"] = "補強材料あり"
        return json.dumps(row)
    result = study.trial.examine(first, runner)
    result["logs"] = calls
    enriched = source(dict(OP="-77"), dict(OP="-10", ChgByASRev="true"))
    return first, result, enriched["packets"][DAY]["evidence"]


def fixture(root):
    data = study.select(*group())
    plan = dict(date=DAY, subjects=digest(data), models=list(study.priority.debate.MODELS),
                held=digest({}), instructions=digest(study.GUIDE))
    return root, {DAY: (plan, data)}, {}, {DAY: {}}


def response(job):
    if job["name"] == "pairs_explain":
        options = job["schema"]["properties"]["S01"]["properties"]["照合する材料"]["enum"]
        return json.dumps(dict(S01=dict(照合する材料=options[0])))
    result = json.loads(respond(dict(job, name="statement_added_after")))
    result["S01"].update(業績面="補強材料あり")
    if job["name"].startswith("pairs_extra"):
        result["S01"]["仮説全体"] = "判断保留"
    return json.dumps(result)


def runner(model, job):
    return dict(text=response(job), reported_model=model, ms=1, input_tokens=1, cached_input_tokens=0, output_tokens=1)


class StatementPairTests(unittest.TestCase):
    def test_triggers_and_context(self):
        previous = dict(OP=-8, Sales=20)
        opinion = dict(業績面="補強材料あり")
        reply = dict(応答="相反する材料を残す")
        for op, sales, expected in [(-11, 19, "両指標が低下"), (-7, 19, ""), (None, 24, "")]:
            current = dict(OP=op, Sales=sales)
            self.assertEqual(study.consider(current, previous, dict(業績面="懸念が強い"), reply), expected)
        self.assertEqual(study.consider(dict(OP=-1, Sales=40), previous, opinion, reply), "補強と赤字継続")
        self.assertEqual(study.consider(dict(OP=None, Sales=40), previous, opinion, reply), "補強と金額不足")
        self.assertEqual(study.consider(dict(OP=10, Sales=40), previous, opinion, reply), "")
        for old in (None, 0, 4):
            self.assertEqual(study.consider(dict(OP=-1, Sales=40), dict(OP=old, Sales=20),
                                           opinion, reply), "補強と当期赤字")

    def test_no_positive_operating_fact_when_both_decline(self):
        row = dict(before=dict(強気="T1", 比較=dict(T1="終値が25日線を上回る")))
        row["extra"] = dict(Sales="売上高は前年同期比で減少", OP="営業赤字が拡大", 当期の注記=[], 前年同期の注記=[])
        choices = study.pair_options(row, dict(Sales=19, OP=-11), dict(Sales=20, OP=-8))
        self.assertNotIn("業績の改善と限界", choices.values())
        self.assertIn("元の主張と業績の限界", choices.values())
        self.assertIn(study.HOLD, choices)
        self.assertIn(study.UNRESOLVED, choices)

    def test_same_prompt_except_explanation(self):
        data = study.select(*group())
        self.assertEqual(data["targets"], {"S01": "補強と赤字継続"})
        asked = {}

        def request(actor, job):
            asked[job["name"]] = (actor, job)
            self.assertNotIn(DAY, job["prompt"])
            self.assertNotIn("-77", job["prompt"])
            return response(job)
        result = study.examine(data, request)
        self.assertEqual([v[0] for v in asked.values()], ["original"]+["peer"]*5)
        first = study.trial.request(data["rows"], "added", "after", data["tests"])
        before = asked["pairs_original_repeat"][1]
        self.assertEqual(first, dict(before, name=first["name"]))
        extra = asked["pairs_extra"][1]
        self.assertEqual(extra["schema"], before["schema"])
        left, right = [json.loads(v["prompt"].splitlines()[1][3:]) for v in (before, extra)]
        right["強気側の応答"]["S01"].pop("照合する材料")
        self.assertEqual(left, right)
        reverse = asked["pairs_extra_reverse"][1]
        for k, val in extra["schema"]["properties"]["S01"]["properties"].items():
            self.assertEqual(val["enum"][::-1], reverse["schema"]["properties"]["S01"]["properties"][k]["enum"])
        entry = result["rows"]["S01"]
        self.assertTrue(entry["fields"]["仮説全体"]["consistent_change"])
        self.assertIn("赤字", entry["explanation"])

    def test_invalid_record_or_answer(self):
        rows, saved, evidence = group()
        saved["logs"][-1]["request"] = "other"
        with self.assertRaises(ValueError):
            study.select(rows, saved, evidence)
        data = study.select(*group())
        self.assertEqual(study.examine(data, lambda *_: "{}")["state"], "held")
        fresh = study.examine(data, lambda actor, job: response(job))
        fresh["rounds"]["explain"]["S01"]["照合する材料"] = "別の企業"
        with self.assertRaises(ValueError):
            study.analyze(data, fresh["rounds"])

    def test_timeout_never_retried(self):
        with TemporaryDirectory() as tmp:
            data = fixture(Path(tmp))

            def fail(*args):
                raise TimeoutError
            for n in (1, 0):
                results, fresh = study.conduct(data, 6, fail)
                self.assertEqual((fresh, results[DAY]["state"]), (n, "held"))

    def test_limit_and_replay(self):
        with TemporaryDirectory() as tmp:
            data = fixture(Path(tmp))
            with self.assertRaises(ValueError):
                study.conduct(data, 7, runner)
            earlier, n = study.conduct(data, 3, runner)
            self.assertEqual(n, 3)
            with self.assertRaises(ValueError):
                study.summarize(data, earlier)
            result, n = study.conduct(data, 3, runner)
            self.assertEqual((n, study.conduct(data)), (3, (result, 0)))
            self.assertEqual(study.summarize(data, result)["fields"]["仮説全体"]["change"], 1)
            invalid = deepcopy(result)
            invalid[DAY]["rows"]["S01"]["explanation"] = study.HOLD
            with self.assertRaises(ValueError):
                study.summarize(data, invalid)
            argv = ["--as-of", DAY, "--from-month", "2026-02-01", "--snapshot", "2026-11-12",
                    "--folder", tmp, "--archive", tmp, "--limit", "0"]
            with patch.object(study, "prepare", return_value=data), redirect_stdout(StringIO()):
                self.assertEqual(study.main(argv), 0)
                self.assertEqual(study.main(argv+["--inspect"]), 0)
