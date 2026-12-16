from copy import deepcopy
import unittest

import team_history_view
import team_risk_view as view
import team_synthesis
from tests.test_team_history_view import sample


def values(a, b, c, d):
    observations = [a, b, c, d]
    return dict(values=observations, **team_synthesis.changes(observations))


def fixture():
    fields = dict(注目=values("仮条件", "仮条件", "T1", "T1"), 確認=values(*(["要確認"]*4)),
                  評価=values("追跡", "判断保留", "追跡", "追跡"), 根拠=values(*(["T2"]*4)))
    row = dict(focus="T1", constrained=True, to_focus=True, **fields)
    return dict(rows=dict(S01=row), logs=[{}]*6, state="complete")


class DisplayTest(unittest.TestCase):
    def setUp(self):
        self.origins = dict(S01=dict(name="例 <b>"))
        self.result = fixture()

    def test_groups_order_changes_masked_condition(self):
        page = view.block([("2026-10-02", self.result, self.origins)], "例A", "例B")
        for text in ("主な反証があった1件", "変わったのは<b>1件", "0/1件", "仮条件", "要確認のみ選択可",
                     "通常　追跡<br>逆順　判断保留", "新しい質問 6回", "例 &lt;b&gt;", "リスク 例B", "統括 例A"):
            self.assertIn(text, page)
        self.assertNotIn("例 <b>", page)
        self.assertIn("比較対象はありません", view.block([], "例A", "例B"))

    def test_incomplete_study_cannot_look_successful(self):
        record = ("2026-12-01", self.result, self.origins)
        for key, change in (("state", "held"), ("logs", [{}]*5), ("rows", {"S02": {}})):
            corrupt = dict(self.result, **{key: change})
            with self.assertRaises(ValueError):
                view.collect([("2026-12-01", corrupt, self.origins)])
        with self.assertRaises(ValueError):
            view.collect([record, record])
        data, series, reports = sample()
        with self.assertRaises(ValueError):
            team_history_view.render(data, series, reports, visibility={})

    def test_historical_page_and_omissions(self):
        data, series, reports = sample()
        checks = {day: deepcopy(self.result) if row["state"] == "complete" else dict(state="not_applicable")
                  for day, row in reports["original"].items()}
        page = team_history_view.render(data, series, reports, visibility=checks)
        for text in ('href="#visibility"', "比較は5日、対象外は2日", "新しい質問 30回", "初回の依頼10回を再利用"):
            self.assertIn(text, page)
        self.assertNotIn("例 <b>", page)
