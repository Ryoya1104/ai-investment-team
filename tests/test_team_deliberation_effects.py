from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_deliberation_effects as study
import team_deliberation_matrix as matrix
import team_deliberation_score as score
from tests.test_team_deliberation_score import fixture, evaluation
from tests.test_team_deliberation_matrix import records


def experiment():
    source, before, after = records()
    extra = fixture()[2]
    for day, row in after.items():
        for k in row["turns"]:
            chosen = ["S01", "S02"] if "questions" in k else ["S01"]
            row["turns"][k] = evaluation(source["packets"][day]["rows"], chosen)
    return source, before, after, extra


class EffectsTest(unittest.TestCase):
    def setUp(self):
        self.source, self.prior, self.new, self.extra = experiment()
        self.panels = matrix.analyze(self.source, self.prior, self.new)
        self.prices = score.analyze(self.source, self.prior, self.extra)

    def test_contrast_and_interaction(self):
        result = study.analyze(self.prices, self.panels)["horizons"]["5"]
        primary = result["primary"]["results"]["full"]
        normal, cash = primary["measured"], primary["with_cash"]
        self.assertEqual((normal["months"], cash["months"]), (6, 7))
        self.assertEqual(list(primary["waiting"].values()), [["dialogue"]])
        self.assertEqual(result["again"]["results"]["full"]["measured"]["months"], 7)
        self.assertEqual(result["primary"]["results"]["new_dates"]["measured"]["months"], 5)
        effects = normal["effects"]
        for k, x in dict(plain=3., guided=-6., question_note=3., reply_note=-6., interaction=-9.).items():
            self.assertAlmostEqual(effects[k]["mean"], x)
            self.assertAlmostEqual(effects[k]["omit_one"][0], x)
            self.assertAlmostEqual(effects[k]["omit_one"][1], x)
        self.assertEqual(effects["plain"]["changed"], 6)
        self.assertEqual(effects["plain"]["removed"], 6)
        self.assertEqual(effects["interaction"]["signs"]["negative"], 6)
        self.assertAlmostEqual(cash["effects"]["interaction"]["mean"], -65/7)
        self.assertAlmostEqual(normal["means"]["etf"], 3.)
        self.assertAlmostEqual(normal["means"]["single"], 5.)

    def test_incomplete_or_mixed(self):
        self.assertEqual(study.contrast({}, cash=False), {"dates": [], "months": 0})
        selected = next(iter(self.panels["observations"].values()))["chosen"]
        selected["questions"] = ["S02"]
        with self.assertRaises(ValueError):
            study.analyze(self.prices, self.panels)
        wrong = dict(self.panels, prior="other")
        with self.assertRaises(ValueError):
            study.analyze(self.prices, wrong)

    def test_no_common_months(self):
        for row in self.panels["observations"].values():
            row["chosen"]["plain_questions"] = []
        result = study.analyze(self.prices, self.panels)["horizons"]["5"]
        summary = result["primary"]["results"]["full"]
        self.assertEqual(summary["measured"]["months"], 0)
        self.assertEqual(summary["with_cash"]["months"], 7)
        self.assertAlmostEqual(summary["with_cash"]["effects"]["plain"]["mean"], 8.)
        self.assertTrue(result["again"]["results"]["full"]["measured"]["months"])

    def test_entry_and_checksum(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            stamp = self.source["date"]
            ref = SimpleNamespace(folder=folder, anchor=stamp, reports={})
            cmd = ["--from-month", "2024-04-01", "--as-of", stamp, "--archive", tmp,
                   "--folder", tmp, "--snapshot", stamp]
            root = folder/"publications"/"reconsider"/stamp
            study.fixed(root/"prices", stamp, self.prices, True)
            with patch.object(score.filing, "load", return_value=(ref, (self.source,))), \
                    patch.object(score.trial, "archive", return_value=({}, {}, dict(history=digest(self.source)))), \
                    patch.object(matrix, "evaluate", return_value=(self.panels, self.prior, self.new)), \
                    patch.object(score.comparison, "evaluate", return_value=(self.extra, {})), \
                    patch.object(score.check, "raw_prices", return_value={}), \
                    patch.object(score.check, "verify"):
                self.assertEqual(study.main([*cmd, "--save"]), 0)
                result = study.evaluate(ref, (self.source,))[0]
                self.assertEqual(result["matrix"], digest(self.panels))
                changed = deepcopy(self.panels)
                changed["scopes"]["full"]["dates"].pop()
                with self.assertRaises(ValueError):
                    study.analyze(self.prices, changed)
