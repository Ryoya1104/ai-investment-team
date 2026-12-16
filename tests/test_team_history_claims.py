from copy import deepcopy
import unittest

from swing.forward import digest
import team_history_claims as study
import team_history_score as scoring
import team_synthesis
from tests.test_team_history_trial import source
from tests.test_team_prices import bar


class ClaimsTest(unittest.TestCase):
    def setUp(self):
        self.source = source()
        self.days = self.source["calendar"]
        self.day = self.days[99]
        self.source["packets"][self.day]["start"] = self.days[0]
        self.market = {d: {c: bar(d, c, 100, 100) for c in ("90120", "13060")} for d in self.days}
        closes = [120, 115, 90, 104, 110, 108]
        for d, c in zip(self.days[99:], closes):
            self.market[d]["90120"] = bar(d, "90120", 100, c)
        row = dict(強気="B1", 単独=dict(評価="追跡", 根拠="B1"), 統括=dict(評価="判断保留", 根拠="B2"))
        review = dict(values=["支持を維持", "支持を維持", "支持を弱める", "判断保留"])
        follow = {"S01": {"仮説": review}}
        self.record = dict(state="complete", initial=dict(rows={"S01": row}),
                           test=dict(state="complete", topics={"S01": dict(強気="B1")},
                                     rows={k: follow for k in team_synthesis.MODELS}))

    def report(self, n):
        score = scoring.score(self.day, n, self.source, {self.day: self.record}, self.market)
        return study.trace(self.source, self.day, self.record, score, self.market)

    def test_different_success_criteria_and_recovery(self):
        one = self.report(1)["rows"]["S01"]
        self.assertEqual(one["status"], "maintained")
        self.assertGreater(one["change_pct"], 0)
        five = self.report(5)
        row = five["rows"]["S01"]
        self.assertEqual((row["status"], row["first"]), ("recovered", self.days[101]))
        counts = study.summarize({self.day: five})
        self.assertEqual(counts["all"]["reached_up"], 1)
        self.assertEqual(counts["all"]["recovered"], 1)
        self.assertEqual(counts["changed_selection"]["total"], 1)
        self.assertEqual(counts["by_stance"]["peer_debate_reversed"]["判断保留"]["total"], 1)
        self.assertEqual(counts["by_stance"]["original_facts"]["支持を維持"]["reached"], 1)
        for item in counts["changed"].values():
            self.assertEqual(item["total"], 1)
        self.market[self.days[100]]["90120"] = bar(self.days[100], "90120", 118, 115)
        summary = study.summarize({self.day: self.report(1)})
        self.assertEqual(summary["all"]["maintained_down"], 1)
        self.assertEqual(summary["all"]["reached"], 0)

    def test_split_recovery_no_future_and_missing_session(self):
        self.market[self.days[101]]["90120"] = bar(self.days[101], "90120", 55, 57, 0.5)
        self.market[self.days[102]]["90120"] = bar(self.days[102], "90120", 56, 50)
        first = self.report(5)["rows"]["S01"]
        self.assertEqual(first["first"], self.days[102])
        self.market[self.days[106]]["90120"] = bar(self.days[106], "90120", 300, 300, 3)
        self.assertEqual(first, self.report(5)["rows"]["S01"])
        del self.market[self.days[103]]["90120"]
        self.assertEqual(self.report(5)["rows"]["S01"]["status"], "missing")
        self.assertEqual(self.report(1)["rows"]["S01"]["status"], "maintained")
        del self.market[self.days[50]]["90120"]
        with self.assertRaises(ValueError):
            self.report(5)

    def test_held_no_claim_and_no_stance(self):
        record = deepcopy(self.record)
        self.record = dict(state="held")
        self.assertEqual(self.report(5), dict(state="held", rows={}))
        self.record = record
        self.record["initial"]["rows"]["S01"]["強気"] = "留保"
        with self.assertRaises(ValueError):
            self.report(5)
        self.record["test"] = dict(state="not_applicable")
        stats = study.summarize({self.day: self.report(5)})
        self.assertEqual(stats["all"]["no_claim"], 1)
        self.assertEqual(stats["all"]["measured"], 0)
        self.assertEqual(stats["has_topic"]["total"], 0)
        self.assertEqual(stats["changed"]["B"]["total"], 0)

    def test_mismatched_market_or_report_cannot_be_used(self):
        scores = scoring.score(self.day, 5, self.source, {self.day: self.record}, self.market)
        for key, value in (("last", self.day), ("first", self.day), ("companies", {"S01": 5})):
            with self.assertRaises(ValueError):
                study.trace(self.source, self.day, self.record, dict(scores, **{key: value}), self.market)
        self.record["initial"]["rows"]["S01"]["強気"] = "T2"
        with self.assertRaises(ValueError):
            self.report(5)
        series = dict(runs={"original": dict(trials="wrong", source=digest(self.source))})
        with self.assertRaises(ValueError):
            study.compare(self.source, series, {"original": {}}, self.market)
