from copy import deepcopy
import unittest

import team_answer_review as review
import team_question_followup as follow
from tests.test_team_question_followup import fixture, saved


def reply(reg, answer, actor="peer", at=None):
    result = saved(reg, reg["deadline"])
    result["logs"] = [dict(name="answer", actor=actor, status="completed", finished=at or reg["frozen_at"]),
                      dict(name="exchange", actor="peer", status="completed", finished=reg["deadline"])]
    other, = [key for key in review.ROLE if key != actor]
    parts = result["rounds"]
    parts["alone"][other]["S01"]["相手への問い"] = review.QUESTION
    parts["answer"][actor]["S01"]["問いへの回答"] = answer
    return result


class AnswerReviewTests(unittest.TestCase):
    def test_explicit_condition_not_final_preference(self):
        args = fixture()
        reg = args[0][1]
        usual = saved(reg, reg["deadline"])
        self.assertNotIn("reconsider", follow.display(*args, usual, None))
        initial = reply(reg, review.CLAIM)
        extra = reply(reg, review.ISSUE, "original", reg["deadline"])
        before = deepcopy((initial, extra))
        page = follow.display(*args, initial, extra)
        self.assertEqual((initial, extra), before)
        self.assertIn("弱気役「別資料」", page)
        self.assertIn("強気役からの問いに弱気役が「主張の条件が崩れた時」", page)
        self.assertIn("弱気役からの問いに強気役が「指摘が改善した時」", page)
        self.assertIn("（寄り付き前）</small>主張", page)
        self.assertIn("（寄り付き以降）</small>弱点", page)
        self.assertIn("2024-08-05 に初めて条件を外れた、2024-08-08 には回復", page)
        self.assertIn("2024-08-08 まで反転を確認できず", page)
        self.assertIn("意見が実際に変わったかは未確認", page)

    def test_both_and_neither(self):
        args = fixture()
        reg = args[0][1]
        first = reply(reg, review.BOTH)
        second = reply(reg, review.NEITHER, "original")
        first["logs"].insert(0, second["logs"][0])
        for field, actor in (("alone", "peer"), ("answer", "original")):
            first["rounds"][field][actor] = second["rounds"][field][actor]
        page = follow.display(*args, first, None)
        self.assertIn("順序や同時性は指定されていません", page)
        self.assertIn("主張と弱点だけでは判断を保留", page)
        self.assertEqual(page.count("data-respondent"), 2)
        self.assertEqual(review.note(review.NEITHER, {}, {}), "主張と弱点だけでは判断を保留。")

    def test_coverage_last_usable_day_and_missing_direction(self):
        args = fixture()
        view = follow.inspect(*args)
        view[5]["claim"] = dict(summary=dict(status="missing"))
        view[5]["issue"].update(values=[-1, None, 0, 1, -1], missing=1, first="2024-08-07")
        text = review.note(review.BOTH, args[-1], view)
        self.assertIn("2024-08-01 まで条件を維持", text)
        self.assertIn("2024-08-07 に反転を観測（比較不能 1日）", text)
        for row in (view[1], view[5]):
            row["issue"] = dict(status="needs_filing")
            row["claim"] = dict(summary=dict(status="missing"))
        self.assertIn("決算で確認", review.fact("issue", view))
        self.assertIn("未判定", review.fact("claim", view))
        self.assertIn("未判定", review.fact("issue", {1: view[20]}))

    def test_other_question_and_wrong_answer_record_rejected(self):
        args = fixture()
        reg = args[0][1]
        for change in (lambda r: r.update(state="held"), lambda r: r.update(date="2024-08-01"),
                       lambda r: r["logs"][0].update(actor="original"),
                       lambda r: r["logs"].append(r["logs"][0]),
                       lambda r: r["logs"][0].update(finished="2020-01-01T00:00:00+09:00"),
                       lambda r: r["rounds"]["answer"]["peer"]["S01"].update(問いへの回答="別の論点とみる")):
            result = reply(reg, review.CLAIM)
            change(result)
            with self.assertRaises(ValueError):
                follow.display(*args, result, None)
