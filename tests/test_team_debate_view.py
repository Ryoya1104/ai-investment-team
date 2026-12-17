from copy import deepcopy
from datetime import datetime
import json
import unittest

from swing.forward import digest
import team_debate_view as page
from tests.test_team_question_limits import sample
from tests.test_team_reply_questions import fixture, run


def example():
    data = sample()
    reg = dict(date="2026-05-18", deadline="2026-05-19T09:00:00+09:00")
    when = reg["deadline"]
    spec = dict(date=reg["date"], subjects=digest(data))
    logs = []

    def answer(actor, task):
        stage = task["name"]
        logs.append(dict(actor=actor, name=stage, request=digest(task), finished=when, status="completed"))
        answers = {}
        for k, kind in page.limits.CASES.items():
            ref = page.limits.identity("S01", k)
            reason = int(stage == "exchange" and actor == "original" and k == "B")
            answers[ref] = dict(直接の確認=kind, 記載なし="主張の指標" if k == "B" else "弱点の指標",
                                見方と理由=page.limits.VIEWS[reason], 次の確認=page.questions.NEXT[0])
        return json.dumps(answers)

    response = page.limits.study(data, answer)
    return (reg, spec, data, dict(response, logs=logs, date=reg["date"], protocol=digest(spec)),
            datetime.fromisoformat(when))


class DebateViewTests(unittest.TestCase):
    def test_issuer_dates_counterfactual_and_disagreement(self):
        args = example()
        self.assertIn("寄り付き以降", page.verify_limits(*args))
        article = page.single_side("S01", args[2], args[3])
        for phrase in ("仮定での結果", "区別 4/4", "弱点の反転で強気役", "自分で再検討", "相手の答えも読んで"):
            self.assertIn(phrase, article)
        for change in (lambda t: t[3].update(date="2026-05-20"), lambda t: t[3]["logs"][1].update(actor="original"),
                       lambda t: t[3]["logs"][0].update(request="other"),
                       lambda t: t[3]["logs"][-1].update(finished="2026-05-19T10:00:00+09:00")):
            bad = deepcopy(args)
            change(bad)
            with self.assertRaises(ValueError):
                page.verify_limits(*bad)
        self.assertEqual(page.verify_limits(args[0], {}, {}, {"state": "not_applicable"}, args[-1]), "")

    def test_exchange_and_observed_returns_are_separate(self):
        _, subjects, result = run()
        info, rows = fixture()
        args = ["S01", rows["S01"], info["cases"]["S01"], subjects["S01"], result, None, None, None]
        text = page.discussion(*args)
        self.assertIn("弱気役から強気役", text)
        self.assertNotIn("実際の値動き", text)
        args[3]["指摘"] = {"T2": "別の資料"}
        with self.assertRaises(ValueError):
            page.discussion(*args)
        day = "2026-05-19"
        point = dict(last=day, status="awaiting_data")
        market = (dict(horizons={"1": point}), dict(scheduled=[day]))
        self.assertIn("日足未受信", page.timeline(market, "S01"))
        point.update(status="not_due")
        self.assertIn("16時30分の照合開始前", page.timeline(market, "S01"))
        point.update(status="measured", companies={"S01": 2.5}, benchmark=-1.0)
        self.assertIn("始値から +2.50%　比較ETFとの差 +3.50pt", page.timeline(market, "S01"))
        point.update(last="2026-05-20")
        with self.assertRaises(ValueError):
            page.timeline(market, "S01")
