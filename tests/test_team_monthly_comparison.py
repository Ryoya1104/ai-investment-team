from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock
import unittest

from swing.forward import digest
import team_monthly_comparison as compare
import team_monthly_score as scores
from tests.test_team_history_score import dataset


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        self.source, self.old, self.market = dataset()
        self.days = list(self.old)
        self.source["overlap"] = [self.days[0]]
        for r in self.old.values():
            r["reused"] = []
            for x in r["initial"]["rows"].values():
                for row in x.values():
                    row["根拠"] = "T2"
        self.charts = scores.summarize(self.source, self.old, self.market)
        self.new = deepcopy(self.source)
        self.new["history"] = digest(self.source)
        for p in self.new["packets"].values():
            p["evidence"] = {k: dict(reason=None) for k in p["rows"]}
            for row in p["rows"].values():
                row["research"] = dict(signals=dict(F1=1), missing=dict(news="no_recent"))
        self.after = deepcopy(self.old)
        for row in self.after.values():
            row["logs"] = [dict(actor="original")]
            row["reused"] = [dict(actor="original"), dict(actor="peer")]
            own = row["initial"]["rows"]
            own["S01"]["統括"] = dict(評価="慎重", 根拠="F2")
            own["S02"]["統括"] = dict(評価="追跡", 根拠="F1")
        fake = patch("team_monthly_quality.audit", return_value={"full": {}})
        fake.start()
        self.addCleanup(fake.stop)

    def report(self):
        return compare.summarize(self.source, self.new, self.charts, self.old, self.after)

    def test_same_members_same_days_and_reuse(self):
        data = self.report()
        self.assertEqual(data["counts"], dict(original=7, peer=0))
        self.assertEqual(data["reused"], dict(original=7, peer=7))
        full = data["summary"]["full"]
        self.assertEqual(full["financial"], 14)
        self.assertEqual(full["recent"], 0)
        self.assertEqual(full["changes"]["統括"], dict(added=7, removed=7, changed=14, reason_changed=14))
        item = data["horizons"]["5"]["comparisons"]
        self.assertEqual(item["new_dates"]["days"], 6)
        means = item["full"]["means"]
        for k, v in dict(chart_single=5, chart_lead=8, filing_single=5, filing_lead=2, all=5, etf=3,
                         chart_gap=3, filing_gap=-3, gap_shift=-6, lead_shift=-6, single_shift=0).items():
            self.assertAlmostEqual(means[k], v)
        self.assertEqual(item["full"]["directions"]["lead_shift"]["negative"], 7)
        self.assertAlmostEqual(item["full"]["excluding_one"]["gap_shift"]["low"], -6)

    def test_different_denominators_and_no_selection(self):
        first, second, third, fourth = self.days[:4]
        self.after[first]["initial"]["rows"]["S02"]["統括"]["評価"] = "慎重"
        self.after[second] = dict(state="held", logs=[], reused=[])
        d = self.source["calendar"][self.source["calendar"].index(third)+1]
        self.market[d]["90130"] = None
        self.old[fourth] = dict(state="held", logs=[], reused=[])
        self.charts = scores.summarize(self.source, self.old, self.market)
        result = self.report()
        self.assertEqual(result["summary"]["full"]["matched"], 10)
        full = result["horizons"]["5"]["comparisons"]["full"]
        self.assertEqual(full["days"], 3)
        self.assertEqual(full["skipped"][first], {"filing_lead": "no_selection"})
        self.assertEqual(full["skipped"][second]["filing_single"], "unanswered")
        self.assertEqual(full["skipped"][third]["all"], "missing")
        self.assertEqual(full["skipped"][fourth]["chart_single"], "unanswered")
        for r in self.after.values():
            r.update(state="held")
        self.assertNotIn("means", self.report()["horizons"]["5"]["comparisons"]["full"])

    def test_blocks_unsealed_or_missing_records(self):
        ref = Mock()
        ref.verified.side_effect = ValueError("未確定")
        with patch("team_monthly_score.evaluate", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "未確定"):
                compare.evaluate(ref, (self.source,))
        ref.verified.side_effect = None
        ref.verified.return_value = self.after
        ref.enriched = self.new
        ref.anchor = self.source["date"]
        with TemporaryDirectory() as temp:
            ref.folder = Path(temp)
            with patch("team_monthly_score.evaluate", return_value=(self.charts, self.old)):
                result = compare.evaluate(ref, (self.source,), save=True)
                self.assertEqual(result, compare.evaluate(ref, (self.source,)))
                self.after[self.days[-1]]["initial"]["rows"]["S01"]["統括"]["評価"] = "判断保留"
                with self.assertRaises(ValueError):
                    compare.evaluate(ref, (self.source,))
        del self.charts["horizons"]["20"]["daily"][self.days[0]]
        with self.assertRaises(ValueError):
            self.report()


class IntegrationTest(unittest.TestCase):
    def test_join_cohort_after_prior_seal_with_f5_and_missing_disclosures(self):
        from tests.test_team_monthly_filing_trial import TrialTest
        fixture = TrialTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        ref = fixture.prepare()
        records, _ = ref.conduct(fixture.settings, 48, fixture.answer)
        ref.conduct(seal=True)
        self.assertEqual(records, ref.verified())
        source = fixture.inputs[0]
        chart = dict(source=digest(source), trials=digest(ref.reports), horizons={
            str(h): dict(daily={}, not_due={d: 0 for d in fixture.days}) for h in (1, 5, 20)})
        result = compare.summarize(source, ref.enriched, chart, ref.reports, records)
        self.assertEqual(result["summary"]["full"]["notes"], 2)
        self.assertIn("F5", result["quality"]["daily"][fixture.days[0]]["S01"]["issues"])
        self.assertEqual(result["horizons"]["5"]["comparisons"]["full"]["pending"], fixture.days)
        altered = deepcopy(records)
        change = altered[fixture.days[0]]["test"]["topics"]["S01"]["根拠資料"]
        change["F5"] = "OTHER"
        with self.assertRaises(ValueError):
            compare.summarize(source, ref.enriched, chart, ref.reports, altered)
