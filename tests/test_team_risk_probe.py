from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_exchange as ex
import team_history as history
import team_history_risk as past
import team_history_trial as trial
import team_risk_probe as probe
import team_session
from tests.test_team_exchange import Script
from tests.test_team_history_trial import source


def answer(model, text):
    return dict(text=text, ms=1, reported_model=model, input_tokens=2, output_tokens=1, cached_input_tokens=0)


def records(job):
    return json.loads(job["prompt"].split("\n")[1].removeprefix("資料 "))


class VisibilityTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.script = Script()
        self.jobs = {}
        self.settings = dict(cli="example")
        meta, self.cases = team_session.source(None)
        self.plan = team_session.plan_for(self.out, meta, self.cases, "gpt-a", self.settings)
        self.initial, _ = team_session.evaluate(self.out, self.plan, self.cases, 14, self.first, probe=True)
        self.args = self.out, self.plan, self.plan, self.cases, self.initial

    def first(self, model, job):
        return answer(model, self.script(job))

    def run_probe(self, model, job):
        self.assertNotIn(job["name"], self.jobs)
        self.jobs[job["name"]] = model, job
        return answer(model, Script()(dict(job, name=job["name"].split("_")[0])))

    def test_content_and_answer_order_and_replay(self):
        before = digest(self.initial)
        first, n = probe.conduct(*self.args, 1, self.run_probe)
        self.assertEqual((first["stop_reason"], n), ("limit", 1))
        done, n = probe.conduct(*self.args, 5, self.run_probe)
        self.assertEqual((done["state"], n, len(self.jobs)), ("complete", 5, 6))
        self.assertEqual(len(done["rows"]), len(self.cases))
        for name, (model, job) in self.jobs.items():
            self.assertEqual(model, "gpt-a")
            role = name.split("_")[0]
            prior = self.script.jobs[role]
            expected = records(prior)
            if name.startswith("risk_blind"):
                expected = {k: ex.pack(c) for k, c in self.cases.items()}
            elif name.startswith("lead_blind"):
                for row in expected.values():
                    del row["リスク"]["注目"]
            self.assertEqual(records(job), expected)
            options = deepcopy(prior["schema"])
            if name.endswith("_reversed"):
                for k, entry in options["properties"].items():
                    if k != "優先":
                        for field in entry["properties"].values():
                            field["enum"].reverse()
            self.assertEqual(job["schema"], options)
        self.assertEqual(before, digest(self.initial))
        self.assertEqual(probe.conduct(*self.args), (done, 0))
        self.assertEqual(probe.conduct(*self.args, 6, self.run_probe), (done, 0))
        self.assertEqual(len(done["logs"]), 6)

    def test_wrong_source_and_failed_answers_stop(self):
        for limit in (-1, True, 7):
            with self.assertRaises(ValueError):
                probe.conduct(*self.args, limit, self.run_probe)
        for field in ("actor", "request"):
            altered = deepcopy(self.initial)
            next(r for r in altered["logs"] if r["name"] == "lead")[field] = "other"
            with self.assertRaises(ValueError):
                probe.conduct(*self.args[:-1], altered, 6, self.run_probe)
        self.assertFalse(self.jobs)
        data, n = probe.conduct(*self.args, 6, lambda m, j: answer(m, "{}"))
        self.assertEqual((n, data["state"], data["stopped_at"]), (1, "held", "risk_blind"))
        self.assertNotIn("rows", data)
        self.assertEqual(probe.conduct(*self.args, 6, self.run_probe), (data, 0))
        self.assertFalse(self.jobs)

    def test_only_both_equal_orders_count_as_change_to_a_shared_point(self):
        rows = self.initial["comparison"]["rows"]
        cases = {k: self.cases[k] for k in ("S01", "S02")}
        answers = dict(risk={}, lead={})
        for name in (*probe.ORDER, "shown"):
            answers["risk"][name] = {k: dict(確認="要確認", 注目="F2" if name.startswith("shown") else "T1")
                                     for k in cases}
            answers["lead"][name] = dict(rows={k: rows[k]["統括"] for k in cases})
        answers["risk"]["blind_reversed"]["S02"]["注目"] = "T2"
        checks = probe.assess(cases, self.initial["comparison"], answers)
        counter = probe.counts(checks)
        self.assertEqual((counter["focus"], counter["to_focus"]), (1, 1))
        self.assertEqual(counter["fields"]["注目"], dict(same=0, changed=1, varied=1))
        self.assertEqual(counter["fields"]["評価"]["same"], 2)
        answers["risk"]["shown_reversed"]["S01"]["注目"] = "T1"
        self.assertEqual(probe.counts(probe.assess(cases, self.initial["comparison"], answers))["to_focus"], 0)

    def test_history_model_roles_sealing_no_dates_and_no_prices(self):
        raw = source()
        asked = []
        dates = list(raw["packets"])

        def run(model, job):
            role = job["name"].split("_")[0]
            self.assertEqual(model, history.MODELS[1 if role == "risk" else 0])
            for text in ("90120", "NEVER_SEND", *dates):
                self.assertNotIn(text, job["prompt"])
            asked.append(job["name"])
            return answer(model, Script()(dict(job, name=role)))

        with self.assertRaises(ValueError):
            past.evaluate(self.out, raw, self.settings, 1, run)
        trial.conduct(self.out, raw, self.settings, 154, self.first)
        trial.conduct(self.out, raw, seal=True)
        with self.assertRaises(ValueError):
            past.evaluate(self.out, raw, dict(cli="other"), 1, run)
        with self.assertRaises(ValueError):
            past.evaluate(self.out, raw, self.settings, 43, run)
        stage, n = past.evaluate(self.out, raw, self.settings, 1, run)
        self.assertEqual((n, len(stage), stage[dates[0]]["state"]), (1, 1, "held"))
        stage, n = past.evaluate(self.out, raw, self.settings, 41, run)
        self.assertEqual((n, len(stage), len(asked)), (35, 7, 36))
        self.assertEqual(stage[dates[2]]["state"], "not_applicable")
        self.assertEqual(len(past.combined(stage)), 6)
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(past.evaluate(self.out, raw), (stage, 0))
