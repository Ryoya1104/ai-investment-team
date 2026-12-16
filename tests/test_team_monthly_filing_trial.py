from copy import deepcopy
import json
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import patch

import team_monthly_trial as monthly
import team_monthly_filings as filings
import team_monthly_filing_trial as trial
from tests.test_light_history import CODE, filing
from tests.test_light_results import prior
from tests.test_light_finance import annual, revision
from tests.test_team_exchange import Script
from tests.test_team_monthly_filings import sample, snapshot


class TrialTest(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.folder = Path(td.name)
        self.settings = {"cli": "mock"}
        data = sample()
        data.update(settings=dict(rebound_guard=True), overlap=[])
        self.inputs = data, {}, None
        self.days = list(data["packets"])
        self.raw = snapshot([filing(FOP="120", SigChgInC="true"), annual(), prior(), revision()])
        self.extended = filings.enrich(data, {CODE: self.raw}, "history")
        self.calls = []
        self.assume_contribution = False

    def answer(self, model, job):
        self.calls.append((model, job))
        text = Script()(job)
        if not self.assume_contribution:
            reply = json.loads(text)
            for item in reply.values():
                if isinstance(item, dict) and "業績への寄与" in item:
                    item["業績への寄与"] = "資料不足"
            text = json.dumps(reply)
        return dict(text=text, ms=1, input_tokens=2, output_tokens=3,
                    cached_input_tokens=0, reported_model=model)

    def prepare(self):
        monthly.conduct(self.folder, self.inputs, self.settings, 44, self.answer)
        monthly.conduct(self.folder, self.inputs, seal=True)
        self.calls.clear()
        return trial.Reference(self.folder, self.inputs, None, self.extended)

    def test_reuse_matching_specialists_across_an_interruption_and_seal(self):
        with self.assertRaises(ValueError):
            trial.Reference(self.folder, self.inputs, None, self.extended)
        r = self.prepare()
        with self.assertRaises(ValueError):
            r.verified()
        with self.assertRaises(ValueError):
            r.conduct({"cli": "different"}, 1, self.answer)
        with self.assertRaises(ValueError):
            r.conduct(self.settings, 49, self.answer)
        part, n = r.conduct(self.settings, 2, self.answer)
        self.assertNotIn("protocol", part[self.days[0]])
        self.assertEqual(n, 2)
        with self.assertRaises(ValueError):
            r.conduct(seal=True)
        full, added = r.conduct(self.settings, 48, self.answer)
        self.assertEqual(n+added, len(self.calls))
        self.assertEqual(set(full), set(self.days))
        for d, result in full.items():
            self.assertEqual(result["state"], "complete")
            self.assertEqual({l["name"] for l in result["reused"]}, {"trend", "breakout"})
            self.assertIn("F5", result["test"]["topics"]["S01"]["論点"])
        self.assertIn("連結範囲の重要な変更", self.calls[0][1]["prompt"])
        for _, job in self.calls:
            self.assertNotIn(job["name"], ("trend", "breakout", "rebound"))
            for private in (*self.days, CODE, "NEVER_SEND", "DiscNo", "DiscDate", "120"):
                self.assertNotIn(private, job["prompt"])
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(r.conduct(seal=True), (full, 0))
            self.assertEqual(r.verified(), full)
        with self.assertRaises(ValueError):
            r.conduct(self.settings, 1, self.answer)
        next(self.folder.glob("sessions/**/calls/trend/*.json")).unlink()
        with self.assertRaises((FileNotFoundError, ValueError)):
            r.verified()

    def test_gap_and_inconsistent_data(self):
        r = self.prepare()
        for key, new in (("code", "105A0"), ("name", "CHANGED")):
            data = deepcopy(self.extended)
            data["packets"][self.days[0]]["rows"]["S01"][key] = new
            with self.assertRaises(ValueError):
                trial.Reference(self.folder, self.inputs, None, data)
        data = deepcopy(self.extended)
        data["packets"][self.days[0]]["rows"]["S01"]["research"]["signals"]["T1"] = -1
        with self.assertRaises(ValueError):
            trial.Reference(self.folder, self.inputs, None, data)
        data = deepcopy(self.extended)
        packet = data["packets"][self.days[0]]
        packet["evidence"]["S01"]["reason"] = "basis_changed"
        with self.assertRaises(ValueError):
            trial.cases_for(packet)
        rows = snapshot([filing(), prior(DocType="3QFinancialStatements_NonConsolidated_JP")])
        data = filings.enrich(self.inputs[0], {CODE: rows}, "version")
        trial.Reference(self.folder, self.inputs, None, data).conduct(self.settings, 1, self.answer)
        self.assertIn("前年と連結・単体", self.calls[0][1]["prompt"])
        self.assertNotIn("F1", self.calls[0][1]["prompt"])
        self.assertTrue(r.reports)

    def test_reuse_saved_failure_without_new_request(self):
        def broken(*args):
            raise RuntimeError()
        for _ in self.days:
            monthly.conduct(self.folder, self.inputs, self.settings, 44, broken)
        monthly.conduct(self.folder, self.inputs, seal=True)
        r = trial.Reference(self.folder, self.inputs, None, self.extended)
        reports, n = r.conduct(self.settings, 48, self.answer)
        self.assertEqual((n, self.calls), (0, []))
        for record in reports.values():
            self.assertTrue(record["failure"]["prior"])
        self.assertEqual(r.conduct(seal=True), (reports, 0))

    def test_unverified_contribution_is_held(self):
        r = self.prepare()
        self.assume_contribution = True
        reports, _ = r.conduct(self.settings, 24, self.answer, through=self.days[0])
        row = reports[self.days[0]]
        self.assertEqual((row["state"], row["stopped_at"]), ("held", "dialogue"))
        self.assertEqual(row["dialogue"]["unsupported"], ["S01_F5"])
        self.assertEqual(r.conduct(through=self.days[0]), (reports, 0))
