from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_monthly_score as score
from tests.test_team_history_score import dataset
from tests.test_team_prices import bar


class MonthScoreTest(unittest.TestCase):
    def setUp(self):
        self.source, self.records, self.market = dataset()
        self.days = list(self.records)
        self.prior = self.days[1]
        self.source["overlap"] = [self.prior]
        self.records[self.prior]["reused"] = [{"actor": "peer"}]
        self.records[self.days[0]]["logs"] = [{"actor": "original"}]

    def measure(self):
        return score.summarize(self.source, self.records, self.market)

    def test_same_days_and_not_yet_due(self):
        dates = self.source["calendar"]
        end = dates.index(self.days[-1])+5
        self.source.update(date=dates[end], calendar=dates[:end+1])
        output = self.measure()
        self.assertEqual(output["counts"], dict(original=1, peer=0))
        self.assertEqual(output["reused"], dict(original=0, peer=1))
        for horizon, size in ((1, 7), (5, 7), (20, 4)):
            result = output["horizons"][str(horizon)]
            full, others = [result["comparisons"][key]["initial"] for key in ("full", "new_dates")]
            self.assertEqual((full["days"], others["days"]), (size, size-1))
            self.assertIn(self.prior, full["paired"])
            self.assertNotIn(self.prior, others["paired"])
            self.assertEqual(len(result["not_due"]), 7-size)
            for d, n in result["not_due"].items():
                self.assertNotIn(d, result["daily"])
                self.assertNotIn(d, full["skipped"])
                self.assertEqual(n, end-dates.index(d))
            self.assertEqual(full["directions"]["delta"], dict(positive=size, negative=0, zero=0))
            self.assertAlmostEqual(full["means"]["delta"], 3)
            self.assertAlmostEqual(result["comparisons"]["full"]["B_reverse"]["means"]["delta"], 6)
            self.assertAlmostEqual(others["differences"]["after_etf_pp"], 5)

    def test_skip_incomplete_days_and_single_influence(self):
        first, second, third, fourth, fifth, *rest = self.days
        self.records[first]["initial"]["rows"]["S02"]["統括"]["評価"] = "追跡"
        self.records[third] = dict(state="held")
        self.records[fourth]["initial"]["rows"]["S01"]["統括"]["評価"] = "慎重"
        self.records[fifth] = dict(state="no_candidates")
        self.source["packets"][fifth]["rows"] = {}
        dates = self.source["calendar"]
        end = dates[dates.index(second)+5]
        self.market[end]["90120"] = bar(end, "90120", 100, 90)
        self.market[dates[dates.index(rest[0])+1]]["90130"] = None
        result = self.measure()["horizons"]["5"]["comparisons"]
        data = result["full"]["initial"]
        self.assertEqual(data["days"], 3)
        self.assertEqual(data["directions"]["delta"], dict(positive=1, negative=1, zero=1))
        self.assertEqual(data["skipped"][third][0], "unanswered")
        self.assertEqual(data["skipped"][fourth][1], "no_selection")
        self.assertEqual(data["skipped"][fifth][0], "no_candidates")
        self.assertEqual(data["skipped"][rest[0]][2], "missing")
        self.assertAlmostEqual(data["excluding_one"]["means"][second], 1.5)
        self.assertAlmostEqual(data["excluding_one"]["low"], -3)
        self.assertAlmostEqual(data["excluding_one"]["high"], 1.5)
        self.assertAlmostEqual(result["new_dates"]["initial"]["means"]["delta"], 1.5)
        del self.records[third]
        with self.assertRaises(ValueError):
            self.measure()

    def test_single_comparable_day_and_all_reused(self):
        self.source["packets"] = {self.prior: self.source["packets"][self.prior]}
        self.records = {self.prior: self.records[self.prior]}
        result = self.measure()["horizons"]["5"]["comparisons"]
        self.assertEqual(result["full"]["initial"]["days"], 1)
        self.assertNotIn("excluding_one", result["full"]["initial"])
        self.assertEqual(result["new_dates"]["initial"]["days"], 0)
        self.assertNotIn("means", result["new_dates"]["initial"])

    def test_cannot_score_before_seal_or_change_saved_result(self):
        inputs = self.source, {}, None
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch("team_monthly_score.histories", side_effect=AssertionError):
                with self.assertRaisesRegex(ValueError, "確定"):
                    score.evaluate(folder, inputs, save=True)
            with patch("team_monthly_trial.verified_results", return_value=self.records), \
                    patch("team_monthly_score.histories", return_value=self.market):
                result = score.evaluate(folder, inputs, save=True)
                self.assertEqual(result, score.evaluate(folder, inputs))
                self.records[self.days[0]] = dict(state="held")
                with self.assertRaises(ValueError):
                    score.evaluate(folder, inputs)
