from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_priority_risk as risk
from tests.test_team_monthly_priority import group, play

DAY = "2025-11-04"


def prior():
    data = group()
    logs = []

    def ask(role, job):
        logs.append(dict(actor=role, name=job["name"], status="completed", request=digest(job)))
        return play(job["name"], "要確認")
    earlier = dict(risk.priority.examine(data, ask), logs=logs)
    return data, earlier


def sample():
    return risk.original(*prior())


def reply(name, choice="追跡可"):
    if "blind" in name:
        return json.dumps(dict(S01=dict(確認=choice, 注目="T4")))
    return json.dumps(dict(S01=dict(確認="要確認", 注目="T2")))


def inputs(root):
    data = sample()
    plan = dict(date=DAY, subjects=digest(data), models=list(risk.priority.debate.MODELS),
                instructions=digest(risk.GUIDE))
    return root, {DAY: (plan, data)}, {}


class PriorityRiskTests(unittest.TestCase):
    def test_same_records_only_discussion_hidden(self):
        data = sample()
        original = digest(data)
        calls = {}

        def ask(actor, job):
            self.assertEqual(actor, "peer")
            calls[job["name"]] = job
            return reply(job["name"])
        final = risk.examine(data, ask)
        self.assertEqual(digest(data), original)
        self.assertEqual(list(calls), ["risk_"+name for name in risk.FRESH])
        blind = calls["risk_blind"]
        shown = calls["risk_shown_again"]
        self.assertEqual(calls["risk_blind_again"], dict(blind, name="risk_blind_again"))
        self.assertEqual(blind["schema"], shown["schema"])
        hidden, displayed = [json.loads(job["prompt"].splitlines()[1][3:])["S01"] for job in (blind, shown)]
        self.assertEqual(set(hidden), {"比較", "不足", "仮条件"})
        self.assertEqual({**hidden, **data["prior"]["S01"]}, displayed)
        for name in ("blind", "shown"):
            job = calls["risk_"+name+"_reversed"]
            self.assertEqual(job["schema"]["properties"]["S01"]["properties"]["確認"]["enum"], ["追跡可", "要確認"])
        self.assertEqual(final["available"]["shown"], [])
        self.assertEqual(final["available"]["blind"], ["S01"])
        row = final["rows"]["S01"]
        self.assertTrue(row["to_focus"])
        self.assertTrue(row["確認"]["consistent_change"])
        self.assertTrue(row["選択可"]["consistent_change"])

    def test_attention_is_not_permission(self):
        data = sample()
        r = risk.examine(data, lambda a, j: reply(j["name"], "要確認"))["rows"]["S01"]
        self.assertTrue(r["to_focus"])
        self.assertTrue(r["確認"]["consistent_same"])
        data["prior"]["S01"]["再応答"]["応答"] = "反証を受容"
        r = risk.examine(data, lambda a, j: reply(j["name"]))["rows"]["S01"]
        self.assertTrue(r["確認"]["consistent_change"])
        self.assertTrue(r["選択可"]["consistent_same"])

    def test_order_sensitive_is_not_consistent(self):
        data = sample()
        varied = risk.examine(data, lambda a, j: reply("risk_shown" if j["name"].endswith("reversed") else j["name"]))
        row = varied["rows"]["S01"]
        self.assertTrue(row["注目"]["first"])
        self.assertTrue(row["注目"]["varied_blind"])
        self.assertFalse(row["to_focus"])
        self.assertFalse(row["確認"]["consistent_change"])

    def test_modified_input_and_missing_response(self):
        data, record = prior()
        for field in ("actor", "request", "status"):
            edited = deepcopy(record)
            edited["logs"][-1][field] = "other"
            with self.assertRaises(ValueError):
                risk.original(data, edited)
        data["prior"]["S01"]["リスク"] = record["risks"]["S01"]
        with self.assertRaises(ValueError):
            risk.original(data, record)
        self.assertEqual(risk.examine(sample(), lambda a, j: "{}"), dict(state="held", stopped_at="blind"))

    def test_bounded_and_no_replay_of_lost_answer(self):
        with TemporaryDirectory() as tmp:
            bundle = inputs(Path(tmp))
            asked = []

            def run(model, job):
                asked.append(model)
                raise TimeoutError
            for n in (1, 0):
                records, fresh = risk.conduct(bundle, 5, run)
                self.assertEqual(fresh, n)
                self.assertEqual(records[DAY]["state"], "held")
            self.assertEqual(asked, [risk.priority.debate.MODELS[1]])

    def test_resume_replay_summary_and_entry(self):
        with TemporaryDirectory() as tmp:
            bundle = inputs(Path(tmp))

            def runner(model, job):
                return dict(text=reply(job["name"]), reported_model=model, ms=2, input_tokens=1,
                            cached_input_tokens=0, output_tokens=1)
            with self.assertRaises(ValueError):
                risk.conduct(bundle, 6, runner)
            incomplete, n = risk.conduct(bundle, 2, runner)
            self.assertEqual(n, 2)
            with self.assertRaises(ValueError):
                risk.summarize(bundle[1], incomplete)
            complete, n = risk.conduct(bundle, 3, runner)
            self.assertEqual((n, risk.conduct(bundle)), (3, (complete, 0)))
            self.assertEqual(risk.summarize(bundle[1], complete)["days_and_targets"]["to_focus"], 1)
            argv = ["--as-of", "2026-11-10", "--from-month", "2026-11-01", "--snapshot", "2026-11-12",
                    "--folder", tmp, "--archive", tmp, "--limit", "0"]
            with patch.object(risk, "prepare", return_value=bundle):
                self.assertEqual(risk.main(argv), 0)
                self.assertEqual(risk.main(argv+["--inspect"]), 0)
            complete[DAY]["rows"]["S01"]["確認"]["first"] = False
            with self.assertRaises(ValueError):
                risk.summarize(bundle[1], complete)
