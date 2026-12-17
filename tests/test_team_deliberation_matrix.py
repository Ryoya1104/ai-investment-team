from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_deliberation_matrix as audit
import team_deliberation_cross as cross
import team_deliberation as trial
from tests.test_team_deliberation_score import fixture, evaluation


def records():
    source, earlier, _ = fixture()
    later = {}
    for day, r in earlier.items():
        r["date"] = day
        later[day] = dict(date=day, state="complete", turns=deepcopy({k: r["turns"][k] for k in cross.ARMS}))
    return source, earlier, later


class TestMatrix(unittest.TestCase):
    def test_stable_change_and_variable(self):
        source, old, new = records()
        record = audit.analyze(source, old, new)
        main = record["scopes"]["full"]
        self.assertEqual(main["all"]["companies"], 14)
        self.assertEqual(main["others"]["companies"], 7)
        self.assertEqual(main["active"]["reply"]["removed"], 7)
        self.assertEqual(main["others"]["reply"]["added"], 6)
        self.assertEqual(main["others"]["reply"]["variable"], 1)
        self.assertEqual(main["all"]["pairs"]["guided"]["tracking"],
                         dict(primary=13, stable=13, variable=1))
        self.assertEqual(record["scopes"]["new_dates"]["all"]["companies"], 12)
        self.assertEqual(main["active"]["note"], {"unchanged": 7})
        self.assertEqual(record["scopes"]["full"]["all"]["pairs"]["plain"]["changes"][1]["added"], 7)

    def test_opposite_only_or_rating(self):
        source, earlier, fresh = records()
        day = next(iter(earlier))
        for name in cross.ARMS:
            row = fresh[day]["turns"][name]
            members = ["S02"] if name in trial.CONTROL else ["S01"]
            fresh[day]["turns"][name] = evaluation(row["rows"], members)
        data = audit.matrix(earlier[day], fresh[day])
        self.assertEqual(data["rows"]["S01"]["reply"], "opposite")
        for name in trial.CONTROL:
            fresh[day]["turns"][name]["rows"]["S02"]["評価"] = "判断保留"
        data = audit.matrix(earlier[day], fresh[day])
        x = data["rows"]["S02"]
        self.assertEqual(x["reply"], "second_only")
        self.assertEqual(x["edges"]["plain"]["change"], ["rating_only"]*3)
        s = audit.summarize([x])["pairs"]["plain"]
        self.assertEqual(s["rating"]["stable"], 1)
        self.assertEqual(s["tracking"]["stable"], 0)

    def test_missing_date_company_and_no_dialogue(self):
        source, earlier, fresh = records()
        day = next(iter(earlier))
        wrong = deepcopy(fresh)
        wrong[day]["turns"]["questions"]["rows"].pop("S01")
        with self.assertRaises(ValueError):
            audit.analyze(source, earlier, wrong)
        wrong = deepcopy(fresh)
        wrong.pop(day)
        with self.assertRaises(ValueError):
            audit.analyze(source, earlier, wrong)
        fresh[day] = dict(state="not_applicable")
        with self.assertRaises(ValueError):
            audit.analyze(source, earlier, fresh)
        earlier[day]["compared"] = False
        result = audit.analyze(source, earlier, fresh)
        self.assertEqual(result["scopes"]["full"]["skipped"][day], "no_dialogue")
        self.assertEqual(result["scopes"]["full"]["active"]["companies"], 6)

    def test_entry_and_protection(self):
        source, earlier, fresh = records()
        with TemporaryDirectory() as tmp:
            params = (Path(tmp), {}, {}, source)
            cmd = ["--folder", tmp, "--input", "fake"]
            with patch.object(trial, "inputs", return_value=params), \
                    patch.object(cross, "prepare", return_value=({}, earlier)), \
                    patch.object(cross, "conduct", return_value=(fresh, 0)):
                self.assertEqual(audit.main([*cmd, "--save"]), 0)
                self.assertEqual(audit.main(cmd), 0)
                day = next(iter(earlier))
                fresh[day]["turns"]["questions"]["rows"]["S01"]["評価"] = "慎重"
                with self.assertRaises(ValueError):
                    audit.evaluate(*params)
