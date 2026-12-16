from copy import deepcopy
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import unittest

import team_history as history
import team_history_score as score
import team_synthesis
from tests.test_team_history_trial import source
from tests.test_team_prices import bar


def dataset():
    data = source()
    records, market = {}, {}
    for d in data["calendar"]:
        market[d] = {c: bar(d, c, 100, x) for c, x in (("90120", 108), ("90130", 102), ("13060", 103))}
    for d, item in data["packets"].items():
        item["rows"] = {k: dict(code=c) for k, c in (("S01", "90120"), ("S02", "90130"))}
        first = {"S01": {"単独": dict(評価="追跡"), "統括": dict(評価="追跡")},
                 "S02": {"単独": dict(評価="追跡"), "統括": dict(評価="慎重")}}
        t = {"S01": {"仮説": dict(values=["判断保留", "判断保留", "支持を維持", "支持を維持"])},
             "S02": {"仮説": dict(values=["支持を維持", "支持を維持", "支持を弱める", "支持を弱める"])}}
        extra = dict(state="complete", topics=deepcopy(t), rows={k: deepcopy(t) for k in team_synthesis.MODELS})
        records[d] = dict(state="complete", initial=dict(rows=first), test=extra, logs=[])
    return data, records, market


class ScoreTest(unittest.TestCase):
    def setUp(self):
        self.data, self.records, self.market = dataset()
        self.days = list(self.records)

    def report(self, n=5):
        return score.summarize(self.data, self.records, self.market)["horizons"][str(n)]

    def test_paired_days_and_control_groups(self):
        for n in (1, 5, 20):
            result = self.report(n)
            base = result["comparisons"]["initial"]
            self.assertEqual(base["days"], 7)
            self.assertEqual(base["totals"], dict(changed=7, common=7, before_count=14, after_count=7))
            self.assertAlmostEqual(base["means"]["delta"], 3)
            self.assertAlmostEqual(base["differences"]["after_etf_pp"], 5)
            self.assertAlmostEqual(base["differences"]["before_all_pct_pp"], 0)
            for k in ("A", "B", "A_reverse", "B_reverse"):
                group = result["comparisons"][k]
                self.assertEqual(group["totals"]["common"], 0)
                self.assertAlmostEqual(group["means"]["delta"], 6)
                self.assertEqual(group["paired"][self.days[0]]["added"], ["S01"])

    def test_equal_dates_do_not_weight_by_number_of_candidates(self):
        self.records[self.days[0]]["initial"]["rows"]["S02"]["単独"]["評価"] = "慎重"
        group = self.report()["comparisons"]["initial"]
        self.assertAlmostEqual(group["means"]["before"], (8 + 6*5)/7)
        self.assertAlmostEqual(group["means"]["delta"], 18/7)
        self.assertEqual(group["totals"]["changed"], 6)

    def test_no_selection_missing_and_held_are_never_zero(self):
        first, second, third, fourth = self.days[:4]
        self.records[first] = dict(state="held", logs=[])
        self.records[second]["initial"]["rows"]["S01"]["統括"]["評価"] = "判断保留"
        self.records[second]["test"] = dict(state="not_applicable")
        session = self.data["calendar"][self.data["calendar"].index(third)+1]
        self.market[session]["90130"] = None
        result = self.report()
        base = result["comparisons"]["initial"]
        self.assertEqual(base["days"], 4)
        self.assertEqual(base["skipped"][first][0], "unanswered")
        self.assertEqual(base["skipped"][second][1], "no_selection")
        self.assertEqual(base["skipped"][third][2], "missing")
        self.assertEqual(result["comparisons"]["A"]["skipped"][second][1], "no_topics")
        self.assertNotIn("pct", result["daily"][second]["groups"]["lead"])
        for d in self.days:
            self.records[d] = dict(state="held")
        self.assertNotIn("means", self.report()["comparisons"]["initial"])
        del self.records[fourth]
        with self.assertRaises(ValueError):
            self.report()

    def test_wrong_period_or_failed_integrity(self):
        first = self.days[0]
        with self.assertRaises(ValueError):
            score.score(first, 2, self.data, self.records, self.market)
        self.records[first]["test"]["rows"]["peer"].pop("S02")
        with self.assertRaises(ValueError):
            self.report()
        self.market[first].pop("13060")
        with self.assertRaisesRegex(ValueError, "比較対象"):
            self.report()

    def test_unsealed_blocked_and_result_changes_rejected(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch("team_history_score.histories", side_effect=AssertionError), \
                    patch("team_history_trial.verified_results", side_effect=[self.records, ValueError("補助試験未確定")]):
                with self.assertRaisesRegex(ValueError, "確定"):
                    score.evaluate(folder, folder, self.data)
            with patch("team_history_trial.verified_results", return_value=self.records), \
                    patch("team_history_score.histories", return_value=self.market):
                with self.assertRaisesRegex(ValueError, "確定"):
                    score.evaluate(folder, folder, self.data)
                saved = score.evaluate(folder, folder, self.data, save=True)
                self.assertEqual(saved, score.evaluate(folder, folder, self.data))
                self.assertEqual(set(saved[0]["runs"]), {"original", "guarded"})
                self.assertEqual(saved[0]["runs"]["original"]["cases"], 14)
                self.assertEqual(saved[0]["runs"]["guarded"]["distinct"], 2)
                self.records[self.days[0]]["state"] = "held"
                with self.assertRaises(ValueError):
                    score.evaluate(folder, folder, self.data)

    def test_price_window_starts_after_signal_and_handles_later_splits(self):
        days = self.data["calendar"]
        d = self.days[0]
        i = days.index(d)
        series = self.market
        series[d]["90120"] = bar(d, "90120", 150, 175)
        series[days[i+1]]["90120"] = bar(days[i+1], "90120", 100, 105, 0.75)
        series[days[i+3]]["90120"] = bar(days[i+3], "90120", 51, 52, 0.5)
        series[days[i+5]]["90120"] = bar(days[i+5], "90120", 51, 54)
        series[days[i+6]]["90120"] = bar(days[i+6], "90120", 11, 11, 0.2)
        self.assertAlmostEqual(self.report(1)["daily"][d]["companies"]["S01"], 5)
        self.assertAlmostEqual(self.report(5)["daily"][d]["companies"]["S01"], 8)
        self.assertEqual(self.report(5)["daily"][d]["last"], self.days[1])

    def test_skips_are_reported_even_if_all_declined(self):
        d = self.days[0]
        self.data["packets"][d]["rows"] = {}
        self.records[d] = dict(state="no_candidates")
        result = self.report()
        self.assertEqual(result["comparisons"]["A"]["days"], 6)
        self.assertEqual(result["comparisons"]["A"]["skipped"][d][:2], ["no_candidates"]*2)
        self.assertNotIn("pct", result["daily"][d]["groups"]["all"])
        self.assertEqual(result["daily"][d]["companies"], {})

    def test_do_not_combine_trials_or_score_held_days(self):
        revised = deepcopy(self.records)
        revised[self.days[0]] = dict(state="held")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with patch("team_history_trial.verified_results", side_effect=[self.records, revised]) as saved, \
                    patch("team_history_score.histories", return_value=self.market):
                record, reports = score.evaluate(folder, folder, self.data, save=True)
        self.assertEqual([a.kwargs["guarded"] for a in saved.call_args_list], [False, True])
        self.assertEqual(reports["guarded"], revised)
        self.assertEqual([r["horizons"]["5"]["comparisons"]["initial"]["days"]
                          for r in record["runs"].values()], [7, 6])
