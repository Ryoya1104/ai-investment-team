from copy import deepcopy
from datetime import date, timedelta
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import team_history as history
import team_history_trial as trial
from tests.test_team_exchange import Script


def source():
    days = [(date(2024, 1, 1) + timedelta(days=i)).isoformat() for i in range(150)]
    packets = {}
    for i, d in enumerate(history.origins(days)):
        signs = dict(T1=1, T2=-1, T3=1, T4=-1, B1=1, B2=-1, R1=0, R2=1)
        signs["B3"] = i % 3 - 1
        research = dict(signals=signs, missing=dict(fundamental="insufficient", news="insufficient"),
                        screen=dict(status="unknown_schedule"))
        row = dict(code="90120", name="NEVER_SEND", research=research)
        packets[d] = dict(date=d, rows={"S01": row} if i != 2 else {})
    return dict(settings=history.protocol(), date=days[-1], packets=packets, calendar=days)


class HistoryTrialTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root, self.data = Path(td.name), source()
        self.calls = []
        self.script = Script()
        self.days = list(self.data["packets"])
        self.settings = dict(cli="mock")

    def answer(self, model, job):
        self.calls.append((model, job))
        return dict(text=self.script(job), ms=1, input_tokens=2, output_tokens=3,
                    cached_input_tokens=0, reported_model=model)

    def test_own_inputs_and_roles(self):
        first, n = trial.conduct(self.root, self.data, self.settings, 22, self.answer, through=self.days[0])
        self.assertEqual(n, 22)
        self.assertEqual(set(first), {self.days[0]})
        self.assertEqual(trial.counts(first), {"original": 13, "peer": 9})
        for model, job in self.calls:
            if job["name"] in ("bear", "risk", "opponent", "control", "after"):
                self.assertEqual(model, history.MODELS[1])
            elif job["name"] in ("single", "bull", "reply", "lead", "own", "response"):
                self.assertEqual(model, history.MODELS[0])
            for word in ["90120", "NEVER_SEND", *self.days]:
                self.assertNotIn(word, job["prompt"])
        self.assertIn("当日値幅の下半分", self.calls[0][1]["prompt"])
        self.assertNotIn("当日値幅の上半分", self.calls[0][1]["prompt"])
        with self.assertRaises(ValueError):
            trial.verified_results(self.root, self.data)
        with self.assertRaises(ValueError):
            trial.conduct(self.root, self.data, seal=True)
        with self.assertRaises(ValueError):
            trial.conduct(self.root, self.data, self.settings, 155, self.answer)

    def test_retry_budget_seal_and_integrity(self):
        part, count = trial.conduct(self.root, self.data, self.settings, 4, self.answer)
        self.assertEqual((part[self.days[0]]["state"], count), ("held", 4))
        full, count = trial.conduct(self.root, self.data, self.settings, 150, self.answer)
        self.assertEqual(len(full), 7)
        self.assertEqual((count, len(self.calls)), (128, 132))
        self.assertEqual(full[self.days[2]]["state"], "no_candidates")
        self.assertFalse(full[self.days[2]]["logs"])
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(trial.conduct(self.root, self.data, seal=True), (full, 0))
            self.assertEqual(trial.verified_results(self.root, self.data), full)
        with self.assertRaises(ValueError):
            trial.conduct(self.root, self.data, self.settings, 1, self.answer)
        changed = deepcopy(self.data)
        changed["packets"][self.days[0]]["rows"]["S01"]["code"] = "90130"
        with self.assertRaises(ValueError):
            trial.verified_results(self.root, changed)
        file = next(self.root.glob("sessions/**/calls/single/*.json"))
        file.unlink()
        with self.assertRaises(ValueError):
            trial.verified_results(self.root, self.data)

    def test_failed_request_is_held_and_never_repeated(self):
        def broken(*args):
            raise RuntimeError("do not include")
        bad, n = trial.conduct(self.root, self.data, self.settings, 22, broken)
        self.assertEqual(n, 1)
        record = bad[self.days[0]]
        self.assertEqual(record["state"], "held")
        self.assertEqual(record["failure"]["job"], "single")
        self.assertEqual(trial.counts(bad), {"original": 1, "peer": 0})
        self.assertNotIn("do not include", str(bad))
        self.assertEqual(trial.conduct(self.root, self.data, self.settings, 1, self.answer,
                                       through=self.days[0]), (bad, 0))
        self.assertFalse(self.calls)

    def test_guard_reuses_only_the_same_requests_after_seal(self):
        first, _ = trial.conduct(self.root, self.data, self.settings, 154, self.answer)
        with self.assertRaises(ValueError):
            trial.conduct(self.root, self.data, self.settings, 154, self.answer, guarded=True)
        trial.conduct(self.root, self.data, seal=True)
        with self.assertRaises(ValueError):
            trial.conduct(self.root, self.data, dict(cli="other"), 154, self.answer, guarded=True)
        with patch("subprocess.run", side_effect=AssertionError):
            after, n = trial.conduct(self.root, self.data, self.settings, 1, self.answer, guarded=True)
        self.assertEqual((n, len(after), len(self.calls)), (0, 7, 132))
        self.assertEqual(trial.counts(after), {"original": 0, "peer": 0})
        for day, report in after.items():
            self.assertEqual(report["state"], first[day]["state"])
            self.assertEqual(report["logs"], [])
            self.assertEqual(report["automatic"], [] if day == self.days[2] else ["S01"])
            expected = [l for l in first[day]["logs"] if l["name"] != "rebound"]
            self.assertEqual(report["reused"], expected)
        with self.assertRaises(ValueError):
            trial.verified_results(self.root, self.data, guarded=True)
        self.assertEqual(trial.conduct(self.root, self.data, guarded=True, seal=True), (after, 0))
        self.assertEqual(trial.verified_results(self.root, self.data), first)
        self.assertEqual(trial.verified_results(self.root, self.data, guarded=True), after)
        with self.assertRaises(ValueError):
            trial.conduct(self.root, self.data, self.settings, 1, self.answer, guarded=True)
        next(self.root.glob("sessions/**/calls/single/*.json")).unlink()
        with self.assertRaises(ValueError):
            trial.verified_results(self.root, self.data, guarded=True)

    def test_guard_asks_only_changed_and_unrun_questions(self):
        import json
        rows = self.data["packets"][self.days[0]]["rows"]
        rows["S02"] = deepcopy(rows["S01"])
        rows["S02"]["research"]["signals"]["R1"] = 1

        def invalid(data):
            for v in data.values():
                v.update(見方="支持材料", 根拠="R2")
            return json.dumps(data)

        self.script = Script(dict(rebound=invalid))
        first, _ = trial.conduct(self.root, self.data, self.settings, 154, self.answer)
        trial.conduct(self.root, self.data, seal=True)
        self.calls.clear()
        part, n = trial.conduct(self.root, self.data, self.settings, 1, self.answer, guarded=True)
        self.assertEqual(n, 1)
        self.assertEqual(self.calls[0][1]["name"], "rebound")
        self.assertNotIn("S01", self.calls[0][1]["prompt"])
        self.assertNotIn("protocol", part[self.days[0]])
        after, added = trial.conduct(self.root, self.data, self.settings, 153, self.answer, guarded=True)
        self.assertEqual(n + added, len(self.calls))
        self.assertEqual(sum(trial.counts(after).values()), len(self.calls))
        self.assertFalse(any(job["name"] in ("single", "trend", "breakout") for _, job in self.calls))
        for day, report in after.items():
            if day == self.days[2]:
                continue
            self.assertEqual(first[day]["state"], "held")
            self.assertEqual(report["state"], "complete")
            self.assertEqual({log["name"] for log in report["reused"]}, {"single", "trend", "breakout"})
            self.assertEqual(report["automatic"], ["S01"])
        trial.conduct(self.root, self.data, guarded=True, seal=True)
        self.assertEqual(trial.verified_results(self.root, self.data), first)

    def test_guard_never_retries_prior_runner_errors(self):
        def fail(*args):
            raise RuntimeError()
        for _ in range(7):
            trial.conduct(self.root, self.data, self.settings, 154, fail)
        trial.conduct(self.root, self.data, seal=True)
        result, n = trial.conduct(self.root, self.data, self.settings, 154, self.answer, guarded=True)
        self.assertEqual((len(result), n), (7, 0))
        self.assertTrue(result[self.days[0]]["failure"]["prior"])
        self.assertEqual(trial.counts(result), {"original": 0, "peer": 0})
