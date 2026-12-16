from copy import deepcopy
from decimal import Decimal as D
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_monthly_check as check
import team_monthly_comparison as comparison
import team_monthly_score as scores
from tests.test_team_history_score import dataset


class MonthlyCheckTest(unittest.TestCase):
    def setUp(self):
        self.source, self.records, market = dataset()
        self.days = list(self.records)
        self.source.update(overlap=self.days[:1])
        for r in self.records.values():
            r["reused"] = []
            for row in r["initial"]["rows"].values():
                for item in row.values():
                    item["根拠"] = "T2"
        self.source["calendar"] = self.source["calendar"][:self.source["calendar"].index(self.days[-1])+6]
        self.source["date"] = self.source["calendar"][-1]
        self.raw = {d: {c: dict(O=b.o, C=b.c, AdjFactor=b.factor) for c, b in bars.items()}
                    for d, bars in market.items()}
        self.saved = scores.summarize(self.source, self.records, market)

    def test_decimal_adjustment_uses_only_in_window_factors(self):
        values = {"1": {"s": dict(O=100, C=105, AdjFactor=D("0.1"))},
                  "2": {"s": dict(O=50, C=60, AdjFactor=D("0.5"))},
                  "3": {"s": dict(O=20, C=25, AdjFactor=D("0.2"))}}
        self.assertEqual(check.percent(values, ["1"], "s"), 5)
        self.assertEqual(check.percent(values, ["1", "2"], "s"), 20)
        self.assertEqual(check.percent(values, ["1", "2", "3"], "s"), 150)
        self.assertIsNone(check.percent(values, ["1", "2"], "missing"))

    def test_comparisons_and_tampering(self):
        args = self.source, self.records, self.raw
        counts = check.verify(*args, self.saved)
        self.assertEqual((counts["companies"], counts["etf"], counts["not_due"]), (36, 18, 3))
        self.assertEqual((counts["groups"], counts["comparisons"]), (198, 30))
        first = self.days[0]
        for mode in ("date", "return", "selection", "mean", "overlap", "not_due"):
            obj = deepcopy(self.saved)
            day = obj["horizons"]["5"]["daily"][first]
            if mode == "date":
                day["first"] = first
            elif mode == "return":
                day["companies"]["S01"] += 0.02
            elif mode == "selection":
                day["groups"]["single"]["members"] = ["S02"]
            elif mode == "mean":
                obj["horizons"]["1"]["comparisons"]["full"]["A"]["means"]["after"] += 0.1
            elif mode == "overlap":
                obj["horizons"]["1"]["comparisons"]["new_dates"]["initial"]["days"] += 1
            else:
                obj["horizons"]["20"]["not_due"].clear()
            with self.assertRaises(ValueError):
                check.verify(*args, obj)

    def test_same_calendar_for_four_groups(self):
        new = deepcopy(self.source)
        new["history"] = digest(self.source)
        for p in new["packets"].values():
            p["evidence"] = {k: dict(reason=None) for k in p["rows"]}
            for row in p["rows"].values():
                row["research"] = dict(signals={}, missing={})
        after = deepcopy(self.records)
        after[self.days[0]]["initial"]["rows"]["S02"]["統括"]["評価"] = "追跡"
        with patch("team_monthly_quality.audit", return_value={}):
            result = comparison.summarize(self.source, new, self.saved, self.records, after)
        args = self.source, self.records, self.raw, result
        tally = check.verify(*args, extra=after)
        self.assertEqual((tally["groups"], tally["comparisons"]), (90, 6))
        with self.assertRaises(ValueError):
            check.verify(*args, extra=self.records)

    def test_both_readonly_entry_points(self):
        params = ["--from-month", "2024-01-01", "--as-of", "2024-05-30", "--folder", "study"]
        with patch("team_monthly_check.private_folder", return_value="study"), \
                patch("team_monthly_trial.load", return_value=(self.source, {}, None)), \
                patch("team_monthly_score.evaluate", return_value=(self.saved, self.records)), \
                patch("team_monthly_check.raw_prices", return_value=self.raw), patch("builtins.print"):
            self.assertEqual(check.main(params), 0)
            with patch("team_monthly_filing_trial.load", side_effect=ValueError("照合前")):
                with self.assertRaisesRegex(ValueError, "照合前"):
                    check.main([*params, "--archive", "archive", "--snapshot", "2024-06-01"])
