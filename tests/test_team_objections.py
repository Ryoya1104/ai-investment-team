from copy import deepcopy
import unittest

import team_objections as view
from tests.test_team_history_view import sample
import team_history_view


def data():
    a = dict(弱気=dict(主な反証="T2", 日足="T2", 決算="F1"), 強気="B1",
             専門=dict(trend=dict(見方="懸念材料", 根拠="T2")))
    concerns = {"T2": "並びを確認", "F1": "開示を確認", "T5": "商いを確認"}
    subject = dict(強気="B1", 論点=concerns, 根拠資料={k: "<数値なし>" for k in concerns})
    rows = {actor: {"S01": dict(重視する懸念=dict(values=vals))} for actor, vals in
            (("original", ["T2", "T2", "F1", "F1"]), ("peer", ["T2", "T5", "F1", "T2"]))}
    rounds = dict(response={"S01_T2": dict(応答="限定的・T3"), "S01_T5": dict(応答="指摘を認める"),
                            "S01_F1": dict(応答="判断保留")},
                  after={"S01_" + key: dict(影響="影響不明") for key in concerns})
    return (dict(complete=True, rows={"S01": a}), dict(state="complete", topics={"S01": subject}, rows=rows),
            dict(state="complete", rounds=rounds))


class ObjectionTest(unittest.TestCase):
    def test_keep_points_no_longer_mentioned(self):
        args = data()
        previous = deepcopy(args)
        rows = view.extract(*args)
        self.assertEqual(args, previous)
        group = rows["S01"]
        self.assertEqual(view.summary(rows.values()), dict(companies=1, issues=3, extra=1, omitted=1, faded=1))
        self.assertEqual(group["T2"]["entry"], "主な反証")
        self.assertEqual(group["F1"]["entry"], "ほかの指摘")
        self.assertEqual(group["T5"]["entry"], "未選択")
        self.assertTrue(group["T5"]["before"])
        self.assertFalse(group["T5"]["after"])
        text = view.company(group, title="閲覧 <例>")
        for value in ("B 逆順", "A 両順", "&lt;例&gt;", "影響は限定的と反論", "弱気の再判定", "確認", "懸念材料",
                      "優先から外れた", "選択なし", "商いを確認", "判断保留", "&lt;数値なし&gt;"):
            self.assertIn(value, text)

    def test_no_comparison_and_corrupt_data(self):
        none = dict(state="not_applicable")
        self.assertFalse(view.extract({}, none, none))
        self.assertFalse(view.findings([]))
        self.assertFalse(view.company({}))
        with self.assertRaises(ValueError):
            view.extract({}, none, dict(state="held"))
        first, study, dialogue = data()
        study["rows"]["original"]["S01"]["重視する懸念"]["values"][0] = "T1"
        with self.assertRaises(ValueError):
            view.extract(first, study, dialogue)
        first, study, dialogue = data()
        first["rows"]["S01"]["強気"] = "T1"
        with self.assertRaises(ValueError):
            view.extract(first, study, dialogue)

    def test_only_the_completed_days_show_objections(self):
        source, series, reports = sample()
        html = team_history_view.render(source, series, reports)
        self.assertEqual(html.count("議論前後の懸念と確認先"), 11)
        self.assertIn("対象の延べ5件", html)
        self.assertIn("対象の延べ6件", html)
        self.assertNotIn("<img", html)
