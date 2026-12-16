import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

import team_debate
from team_order_probe import compare, reverse_sources
from team_trial import Session
from tests.test_team_debate import fixture


class ProbeTest(unittest.TestCase):
    def setUp(self):
        self.job = team_debate.question("bear", "S01", "2024-08-01T01:00:00+09:00", "弱気側",
                                        {"bull": {"source": "level", "verdict": "支持"}},
                                        team_debate.object_schema(source=["level", "growth"],
                                                                  verdict=["反論", "留保"], issue=["仮の争点"]))

    def test_only_source_order_changes(self):
        old = deepcopy(self.job)
        after = reverse_sources(self.job)
        self.assertEqual(self.job, old)
        self.assertEqual(reverse_sources(after), old)
        self.assertEqual(after["prompt"].split("<資料>")[1], old["prompt"].split("<資料>")[1])
        self.assertEqual(after["schema"]["properties"]["source"]["enum"], ["growth", "level"])
        after["schema"]["properties"]["source"]["enum"].reverse()
        with self.assertRaises(ValueError):
            reverse_sources(after)

    def test_matched_answers_missing_invalid_and_different_model(self):
        day = "2024-07-31"
        brief = {"packet": {"date": day, "inputs": {"decision_time": self.job["cutoff"]}}, "input_sha256": "1"}
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)

            def session(path, response, model="fixture"):
                def runner(name, prompt, schema):
                    return dict(model=name, text=response, ms=1, tokens=1)
                return Session(folder / path, brief, model, {"seed": 2}, runner, int(response is not None))

            baseline = session("base", fixture(self.job))
            original = json.loads(baseline(self.job))
            report = dict(date=day, calls=baseline.calls, candidates={"S01": dict(debate={"bear": original})})
            after = fixture(reverse_sources(self.job))
            probe = session("probe", after)
            row, = compare(baseline.out, report, probe)
            self.assertEqual(row["changed"], ["source"])
            self.assertEqual(row["after"]["source"], "growth")
            self.assertEqual(compare(baseline.out, report, session("probe", None)), [row])
            for sub, text, status in [("missing", None, "unanswered"), ("bad", "{}", "invalid")]:
                self.assertEqual(compare(baseline.out, report, session(sub, text))[0]["status"], status)
            with self.assertRaises(ValueError):
                compare(baseline.out, report, session("different", None, "other"))
            report["calls"][0]["prompt"] = "wrong"
            with self.assertRaises(ValueError):
                compare(baseline.out, report, probe)
