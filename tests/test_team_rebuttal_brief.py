from copy import deepcopy
import unittest

import team_rebuttal as rt
import team_rebuttal_brief as brief
from tests.test_team_rebuttal import sources, run


class BriefTest(unittest.TestCase):
    def setUp(self):
        original, latest, topics, rounds = sources()
        self.items = rt.prepare(original, latest, topics, rounds)
        self.report, _ = run(self.items)
        self.choices = {"S01": {key: dict(entry="未選択", before=True, after=False,
                                          response=rounds["response"]["S01_"+key]["応答"])
                                 for key in topics["S01"]["論点"]}}
        self.spec = dict(horizon=5)

    def test_pending_and_changed_facts_are_different(self):
        rows = brief.build_day(self.spec, self.report, self.choices)
        issues = rows["S01"]["issues"]
        self.assertEqual({k: v["status"] for k, v in issues.items()},
                         dict(T2="above", T5="middle", B1="below", F1="pending", F5="pending"))
        self.assertEqual(issues["F1"]["reasons"], ["missing"])
        self.assertEqual(issues["F5"]["reasons"], ["note"])
        public = brief.handoff(rows)["S01"]["指摘"]
        self.assertEqual(public["T5"]["別指標での補足"], rt.observation("B2", 1))
        self.assertEqual(public["T5"]["根拠"], rt.observation("T5", 0))
        self.assertNotIn("根拠", public["F1"])
        self.assertTrue(all(row["faded"] for row in issues.values()))

    def test_wrong_citation_cannot_be_overruled_by_other_answers(self):
        group = self.report["results"]["normal"]
        turn = group["rounds"]["base"]["independent"]
        q = next(q for q, row in self.items.items() if row["key"] == "T2")
        turn["answers"][q]["直接の根拠"] = rt.ABSENT
        with self.assertRaisesRegex(ValueError, "保存した採点"):
            brief.build_day(self.spec, self.report, self.choices)
        turn["marks"] = rt.score(rt.panel(self.items, "normal"), turn["answers"])
        company = brief.build_day(self.spec, self.report, self.choices)["S01"]
        row = company["issues"]["T2"]
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["reasons"], ["evidence", "unstable"])
        self.assertIsNone(row["fact"])

    def test_wrong_target_and_missing_issue_rejected(self):
        changed = deepcopy(self.choices)
        changed["S01"]["T5"]["response"] = rt.dialog.ADMIT
        with self.assertRaises(ValueError):
            brief.build_day(self.spec, self.report, changed)
        del self.choices["S01"]["F5"]
        with self.assertRaises(ValueError):
            brief.build_day(self.spec, self.report, self.choices)

    def test_masked_claim_is_held_even_with_regular_facts(self):
        q = next(q for q, row in self.items.items() if row["key"] == "B1")
        turn = self.report["results"]["masked"]["rounds"]["reverse"]["both"]
        turn["answers"][q]["判定"] = rt.DOWN
        turn["marks"] = rt.score(rt.panel(self.items, "masked"), turn["answers"])
        row = brief.build_day(self.spec, self.report, self.choices)["S01"]["issues"]["B1"]
        self.assertIn("unsupported", row["reasons"])
        self.assertIsNone(row["fact"])
