import unittest

import team_focus as focus
import team_history_view
from tests.test_team_history_view import sample


def item(attention="B3", main="B3", lead="B3", tracked=False):
    return dict(弱気=dict(日足=main, 決算="F1", 主な反証=main) if main else None,
                リスク=dict(注目=attention, 確認="要確認"), 単独=dict(評価="追跡", 根拠="T1"),
                統括=dict(評価="追跡" if tracked else "判断保留", 根拠=lead))


class FocusTest(unittest.TestCase):
    def test_only_exact_observation_and_forced_review(self):
        result = focus.classify(item())
        self.assertTrue(result["triple"] and result["changed"])
        html = focus.explanation(dict(gate="unknown_schedule"), item())
        self.assertIn("三者が同じ観測", focus.summary([item()]))
        self.assertIn("根拠は1件", html)
        self.assertIn("仮条件により", html)
        for attention, kind in (("仮条件", "condition"), ("資料不足", "condition"), ("F1", "secondary"),
                                ("B2", "other"), ("B3", "same")):
            r = item(attention, lead="T1", tracked=True)
            classified = focus.classify(r)
            self.assertEqual(classified["kind"], kind)
            self.assertFalse(classified["triple"] or classified["changed"])
            self.assertNotIn("仮条件により", focus.explanation(dict(gate="passed"), r))
        with self.assertRaises(ValueError):
            focus.explanation(dict(gate="passed"), item("<img>"))

    def test_no_claim_is_not_agreement_including_summary(self):
        no_claim = item("仮条件", None, "留保", True)
        self.assertFalse(focus.classify(no_claim)["has_focus"])
        self.assertIn("主な反証の選択はありません", focus.summary([no_claim]))
        self.assertEqual(focus.summary([]), "")
        rows = [item(), item(lead="T1"), item("F1"), no_claim]
        html = focus.summary(iter(rows))
        for v in ("延べ4件", "反証があった3件", "同じ観測を挙げたのは2件", "変わった3件", "統括もその観測を挙げたのは1件"):
            self.assertIn(v, html)

    def test_history_groups_exclude_held_days(self):
        source, series, reports = sample()
        page = team_history_view.render(source, series, reports)
        self.assertEqual(page.count("同じ根拠を繰り返していないか"), 2)
        for n in (5, 6):
            self.assertIn(f"初回の議論の延べ{n}件", page)
        self.assertEqual(page.count("<th>リスクの注目点</th>"), 11)
