from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_deliberation_cash as testbed
import team_deliberation_score as score
import team_monthly_cash as cash
from team_session import fixed
from tests.test_team_deliberation_score import fixture, evaluation
from tests.test_team_monthly_attribution import sample


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.source, self.studies, self.extra = fixture()
        _, _, self.chart, self.market = sample()
        self.extra["chart"] = digest(self.chart)
        self.spec = {"date": self.source["date"]}
        self.dates = list(self.studies)

    def measure(self):
        self.prices = score.analyze(self.source, self.studies, self.extra)
        self.prior = cash.simulate(self.source, self.spec, self.chart, self.market, self.extra)
        return self.compare()["results"]

    def compare(self):
        return testbed.simulate(self.source, self.spec, self.chart, self.market,
                                self.extra, self.prior, self.prices)

    def test_amounts_matches_and_waits(self):
        summary = self.measure()
        record = summary["full"]
        self.assertTrue(record["exact"])
        self.assertEqual(len(record["runs"]), 6)
        self.assertEqual(len(summary["new_dates"]["dates"]), 6)
        self.assertEqual(len(record["runs"]["forward_5"]), 11)
        baseline = record["runs"]["forward_5"]
        self.assertEqual(baseline["dialogue"]["no_selection"], 1)
        self.assertEqual(D(baseline["questions"]["net"]), D("789.6")*7)
        self.assertEqual(D(baseline["dialogue"]["net"]), D("189.9")*6)
        main = record["pairs"]["forward_5"]["primary"]
        self.assertEqual(D(main["net"]), D("189.9")*6-D("789.6")*7)
        self.assertEqual(main["tracking"], self.dates)
        self.assertEqual(main["allocated"], self.dates)
        self.assertFalse(main["carry"])
        self.assertEqual(main["signs"]["negative"], 7)
        self.assertEqual(D(record["pairs"]["reverse_0"]["again"]["net"]), -4200)
        self.assertEqual(D(record["leave_out"][self.dates[1]]["rerun"]), D("-599.7")*6)
        self.assertTrue(all(D(x["rerun"]) == D(x["fixed"]) for x in record["leave_out"].values()))

    def test_recompute_budget_even_when_members_match(self):
        # 最初の差により片方の口座だけで次の月に枠に入る。
        d = self.dates[1]
        row = self.studies[d]["turns"]
        row["dialogue"] = evaluation(row["questions"]["rows"], ["S01"])
        self.market[self.source["calendar"][self.source["calendar"].index(d)+1]]["90120"]["O"] = 1502
        full = self.measure()["full"]
        main = full["pairs"]["forward_5"]["primary"]
        self.assertNotIn(d, main["tracking"])
        self.assertIn(d, main["carry"])
        self.assertEqual(full["runs"]["forward_5"]["dialogue"]["history"][d]["skipped"]["S01"], "opening")
        omitted = full["leave_out"][self.dates[0]]
        self.assertNotEqual(D(omitted["rerun"]), D(omitted["fixed"]))

    def test_no_dates_or_reduced_scope(self):
        for d in self.dates[:-1]:
            self.studies[d]["compared"] = False
        full = self.measure()["full"]
        self.assertFalse(full["exact"])
        self.assertFalse(full["leave_out"])
        self.assertEqual(set(full["excluded"].values()), {"no_dialogue"})
        self.studies[self.dates[-1]]["compared"] = False
        empty = self.measure()["full"]
        self.assertFalse(empty["dates"])
        self.assertEqual(empty["pairs"]["forward_5"]["primary"]["months"], 0)
        self.assertEqual(empty["runs"]["forward_5"]["dialogue"]["status"], "no_months")

    def test_stale_chart_dates_or_history_stop(self):
        self.measure()
        self.prior["results"]["full"]["runs"]["reverse_10"]["filing_lead"]["net"] = "0"
        with self.assertRaises(ValueError):
            self.compare()
        self.measure()
        self.prices["horizons"]["5"]["results"]["new_dates"]["dates"].pop()
        with self.assertRaises(ValueError):
            self.compare()
        self.measure()
        self.chart["extra"] = True
        with self.assertRaises(ValueError):
            self.compare()

    def test_fixed_results_and_entry(self):
        self.measure()
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            stamp = self.source["date"]
            ref = SimpleNamespace(folder=folder, anchor=stamp)
            args = ["--from-month", "2024-04-01", "--as-of", stamp, "--archive", tmp,
                    "--folder", tmp, "--snapshot", stamp]
            self.spec = cash.plan(folder, self.source, save=True)
            fixed(folder/"scores", stamp, self.chart, True)
            self.measure()
            with patch.object(score.filing, "load", return_value=(ref, (self.source,))), \
                    patch.object(score, "evaluate", return_value=(self.prices, self.market, self.studies, self.extra)):
                with self.assertRaises(ValueError):
                    testbed.main([*args, "--save"])
                fixed(folder/"cash-with-filings", stamp, self.prior, True)
                self.assertEqual(testbed.main([*args, "--save"]), 0)
                data, *_ = testbed.evaluate(ref, (self.source,))
                self.assertEqual(data["prices"], digest(self.prices))
                self.assertEqual(data["previous"], digest(self.prior))
                self.assertFalse(data["orders"])
                self.assertEqual(data["new_models"], 0)
