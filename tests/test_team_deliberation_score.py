from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_deliberation as trial
import team_deliberation_score as score
import team_exchange as ex
from tests.test_team_monthly_attribution import sample
from tests.test_team_monthly_weights import comparisons


def evaluation(codes, members):
    return dict(priority=ex.SKIP, rows={c: dict(評価="追跡" if c in members else "慎重", 根拠="T1") for c in codes})


def fixture():
    source = sample()[0]
    prices = comparisons()[0]
    prices["overlap"] = source["overlap"]
    studies = {}
    for i, (d, packet) in enumerate(source["packets"].items()):
        names = packet["rows"]
        turns = {k: evaluation(names, ["S02"]) for k in ("original", *trial.ARMS)}
        for k in trial.CONTROL:
            turns[k] = evaluation(names, ["S01"])
        if i == 1:
            turns["dialogue"] = evaluation(names, [])
        r = trial.outcome({"S01": {"論点": {"T2": "確認"}}}, turns)
        studies[d] = dict(r, compared=True)
    return source, studies, prices


class ScoreTest(unittest.TestCase):
    def setUp(self):
        self.source, self.results, self.prices = fixture()
        self.days = list(self.results)

    def compute(self):
        return score.analyze(self.source, self.results, self.prices)["horizons"]

    def test_tracking_and_rating_are_different(self):
        day = self.days[0]
        record = self.results[day]
        for key in trial.CONTROL:
            record["turns"][key]["rows"]["S01"]["評価"] = "判断保留"
        record.update(trial.outcome({"S01": {"論点": {"T2": "確認"}}}, record["turns"]))
        changed = score.decision_changes(self.results, [day])
        a = changed["daily"][day]["S01"]
        self.assertTrue(a["stable_rating"])
        self.assertEqual(a["change"], "same")
        self.assertEqual(changed["counts"]["rating_only"], 1)
        self.assertEqual(changed["counts"]["stable_added"], 1)
        self.assertEqual(changed["counts"]["direct_changed"], 0)
        other = score.decision_changes(self.results, [self.days[1]])
        self.assertFalse(other["daily"][self.days[1]]["S02"]["stable_tracking"])

    def test_dates_and_cash(self):
        r = self.compute()
        group = r["5"]["results"]["full"]["pairs"]
        primary = group["primary"]
        self.assertEqual(primary["no_selection"], [self.days[1]])
        p, a = primary["measured"], primary["with_cash"]
        self.assertEqual([p[k] for k in ("days", "added", "removed", "changed")], [6]*4)
        self.assertAlmostEqual(p["mean"], -6.)
        self.assertAlmostEqual(p["means"]["etf"], 3.)
        self.assertAlmostEqual(p["means"]["single"], 5.)
        self.assertAlmostEqual(p["means"]["original"], 2.)
        self.assertEqual(p["signs"]["negative"], 6)
        self.assertEqual(a["days"], 7)
        self.assertAlmostEqual(a["mean"], -44/7)
        self.assertAlmostEqual(a["omit_one"][0], -38/6)
        self.assertAlmostEqual(a["omit_one"][1], -6.)
        self.assertEqual(group["again"]["measured"]["days"], 7)
        self.assertEqual(group["reverse"]["measured"]["changed"], 7)
        self.assertEqual(r["5"]["results"]["new_dates"]["pairs"]["primary"]["measured"]["days"], 5)

    def test_separate_pending_missing_no_topics(self):
        current = self.prices["horizons"]["20"]
        day = self.days[-1]
        available = self.source["calendar"].index(day)+20
        self.source["calendar"] = self.source["calendar"][:available]
        current["daily"].pop(day)
        current["not_due"][day] = 19
        self.results[self.days[0]]["compared"] = False
        self.results[self.days[1]] = dict(state="not_applicable")
        current["daily"][self.days[2]]["companies"]["S01"] = None
        skipped = self.compute()["20"]["results"]["full"]["excluded"]
        self.assertEqual(list(skipped.values()), ["no_dialogue", "incomplete", "missing", "not_due"])
        current["not_due"].clear()
        with self.assertRaises(ValueError):
            self.compute()

    def test_original_and_turns(self):
        turns = self.results[self.days[0]]["turns"]
        turns["original"]["priority"] = "S02"
        with self.assertRaises(ValueError):
            self.compute()
        turns["original"] = evaluation(["S01", "S02"], ["S01"])
        with self.assertRaises(ValueError):
            self.compute()
        turns.pop("dialogue_again")
        with self.assertRaises(ValueError):
            self.compute()

    def test_entry_and_frozen_report(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            stamp = self.source["date"]
            ref = SimpleNamespace(folder=folder, anchor=stamp, reports={})
            packets = dict.fromkeys(self.results)
            args = ["--from-month", "2024-04-01", "--as-of", stamp, "--archive", tmp,
                    "--folder", tmp, "--snapshot", stamp]
            with patch.object(score.filing, "load", return_value=(ref, (self.source,))), \
                    patch.object(trial, "archive", return_value=(packets, {}, dict(history=digest(self.source)))), \
                    patch.object(trial, "conduct", return_value=(self.results, 0)), \
                    patch.object(score.comparison, "evaluate", return_value=(self.prices, {})), \
                    patch.object(score.check, "raw_prices", return_value={}), \
                    patch.object(score.check, "verify"):
                self.assertEqual(score.main([*args, "--save"]), 0)
                expected, *_ = score.evaluate(ref, (self.source,))
                self.assertEqual(expected["trials"], digest(self.results))
                self.results[self.days[-1]]["turns"]["timing"]["rows"]["S01"]["評価"] = "追跡"
                with self.assertRaises(ValueError):
                    score.evaluate(ref, (self.source,))
