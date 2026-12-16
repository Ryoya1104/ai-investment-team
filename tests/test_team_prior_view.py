import unittest

import team_dashboard
import team_exchange
import team_history_view
import team_prior
import team_prior_view as prior
from tests.test_team_history_view import sample


class PriorViewTest(unittest.TestCase):
    def setUp(self):
        self.rows = {"S01": dict(name="例示 <img>", research=dict(
            signals=dict(T2=1, B1=-1), missing={role: "insufficient" for role in team_exchange.ROLES
                                               if role not in ("trend", "breakout")},
            screen=dict(status="unknown_schedule")))}
        raw = dict(S01_B1=dict(影響="中立", 関連="別の論点"))
        choices = dict(neither="裏付け不足", prior="中立", reply="仮説を弱める", both="影響不明")
        answers = {k + rev: dict(S01_B1=dict(影響=v, 関連="別の論点"))
                   for k, v in choices.items() for rev in ("", "_reverse")}
        answers["both_reverse"]["S01_B1"]["影響"] = "中立"
        self.result = dict(state="complete", logs=[{}]*8, rows=team_prior.analyze(raw, answers))

    def test_derive_each_contrast_and_label_without_doubling(self):
        samples = [("2026-10-02", self.result, self.rows), ("2026-10-09", dict(state="not_applicable"), {})]
        page = prior.block(samples, "<model>", historical=True)
        for term in ("1/1件", "0/1件", "1日・延べ1論点", "元の回答不足は1日", "逆順　中立", "新しい質問 8回",
                     "例示 &lt;img&gt;", "初回試験の完了日", "指定モデル B　&lt;model&gt;", "根拠との関連", "60日高値", "中立」と「影響不明", "分かれた論点"):
            self.assertIn(term, page)
        self.assertNotIn("<img>", page)
        self.assertNotIn("初回試験の完了日", prior.block(samples, "B"))
        self.assertIn("比較できる論点はありません", prior.block(samples[1:], "B"))
        totals = team_prior.totals(self.result["rows"])
        for key in team_prior.QUESTIONS:
            for counts in totals[key].values():
                self.assertEqual(sum(counts.values()), 1)
        self.assertEqual(totals["影響"]["add_prior_with_reply"]["varied"], 1)

    def test_identifiers_and_incomplete_are_checked(self):
        entry = "2026-10-02", self.result, self.rows
        with self.assertRaises(ValueError):
            prior.block([entry, entry], "B")
        with self.assertRaises(ValueError):
            prior.block([(entry[0], self.result, {})], "B")
        self.result["logs"].pop()
        with self.assertRaises(ValueError):
            prior.block([entry], "B")
        self.result["state"] = "held"
        with self.assertRaises(ValueError):
            prior.block([entry], "B")
        data, scores, reports = sample()
        with self.assertRaises(ValueError):
            team_history_view.render(data, scores, reports, {})
        with self.assertRaises(ValueError):
            team_dashboard.build(None, None, None, False, prior=True)
