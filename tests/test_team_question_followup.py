from copy import deepcopy
from dataclasses import replace
import unittest

from swing.forward import digest
import team_question_followup as follow
from tests.test_team_claim_numbers import data
from tests.test_team_hypotheses import history


def fixture():
    reg, _, timeline, marks = data()
    market, periods = {}, {}
    for n, prices in timeline.items():
        entry = dict(status=prices["status"], first=reg["scheduled"][0], last=prices["last"])
        if n in marks:
            series = marks[n]["12340"]
            series[99] = replace(series[99], volume=50)
            market[n] = (digest(reg), marks[n])
            entry["companies"] = {k: v["pct"] for k, v in prices["companies"].items()}
        periods[str(n)] = entry
    reference = dict(status="compared", claim="B1", focus="T5", code="12340")
    topic = dict(主張={"B1": ""}, 指摘={"T5": ""}, 見直す条件=follow.ex.CHECKS["B1"])
    return (dict(date=reg["date"], horizons=periods), reg), market, "S01", reference, topic


def saved(reg, finished):
    return dict(date=reg["date"], state="complete", logs=[dict(finished=finished)],
                rounds=dict(alone={k: {"S01": {"相手への問い": next(iter(follow.trial.QUESTIONS))}}
                                   for k in follow.trial.ACTORS},
                            answer={k: {"S01": {"問いへの回答": "持続性を疑う"}} for k in follow.trial.ACTORS},
                            exchange={"original": {"S01": {"次の確認": "弱点"}},
                                      "peer": {"S01": {"次の確認": "別資料"}}}))


class QuestionFollowupTests(unittest.TestCase):
    def test_high_recovery_weak_volume_and_prices_are_separate(self):
        args = fixture()
        initial = deepcopy(args)
        states = follow.inspect(*args)
        self.assertEqual(args, initial)
        self.assertEqual(states[1]["claim"]["summary"]["status"], "maintained")
        self.assertEqual(states[5]["claim"]["summary"]["status"], "recovered")
        self.assertEqual(states[5]["issue"]["values"], [-1]*5)
        self.assertGreater(states[5]["move"]["pct"], 0)
        self.assertEqual(states[20]["status"], "not_due")
        reg = args[0][1]
        page = follow.display(*args, saved(reg, reg["frozen_at"]), saved(reg, reg["deadline"]))
        for phrase in ("強気役「弱点」", "弱気役「別資料」", "寄り付き前", "寄り付き以降", "弱点は残る",
                       "一度外れて回復", "主張の条件を維持", "期間未到来", "翌営業日の始値", "平均出来高の比"):
            self.assertIn(phrase, page)

    def test_revised_claim_financial_lag_and_partial_market(self):
        args = fixture()
        data, reg = args[0]
        args[3].update(claim="F2")
        args[4].update(主張={"F2": ""}, 見直す条件=follow.ex.CHECKS["F2"])
        data["horizons"]["20"].update(status="awaiting_data")
        data["horizons"]["5"].update(status="partial")
        data["horizons"]["5"]["companies"]["S01"] = None
        args[1][5][1]["12340"] = None
        page = follow.display(*args, saved(reg, reg["deadline"]), None)
        for phrase in ("登録時とは異なる主張", "別途、決算で確認", "日足不足", "価格不足", "日足未受信"):
            self.assertIn(phrase, page)
        self.assertNotIn("主張の条件を維持", page)
        args[3].update(focus="F1")
        args[4].update(指摘={"F1": ""})
        self.assertEqual(follow.inspect(*args)[1]["issue"]["status"], "needs_filing")

    def test_equal_missing_then_reversal_and_daily_high(self):
        bars = history([100]*99+[99, 100, 110, 109, 55, 56])
        bars[103] = replace(bars[103], factor=0.5)
        dates = [b.date for b in bars[100:]]
        values = follow.path.trace(bars, "12340", bars[99].date, dates, ["B1"])["B1"]
        self.assertEqual(values["values"], [0, 1, -1, 0, 1])
        for i, sign in enumerate(values["values"], 100):
            text = follow.detail(bars, i, "B1", sign)
            self.assertIn("この日の直前60日高値", text)
        for sign, word in ((0, "反転は未確認"), (1, "比較の向きが反転"), (None, "比較不能")):
            cell = follow.issue_cell("T5", dict(status="observed", values=[sign], first=None,
                                               missing=int(sign is None), detail=None))
            self.assertIn(word, cell)

    def test_wrong_issuer_day_tampered_prices_or_earlier_path(self):
        for change in (lambda x: x[3].update(code="56780"), lambda x: x[4].update(指摘={"T2": ""}),
                       lambda x: x[1].update({20: x[1][5]}), lambda x: x[1].update({1: ("other", {})}),
                       lambda x: x[0][0]["horizons"]["5"].update(last="2022-01-01"),
                       lambda x: x[0][0]["horizons"]["1"]["companies"].update(S01=42)):
            args = fixture()
            change(args)
            with self.assertRaises(ValueError):
                follow.inspect(*args)
        args = fixture()
        day = args[1][1][1]["12340"]
        day[-1] = replace(day[-1], c=99)
        args[0][0]["horizons"]["1"]["companies"]["S01"] = follow.numeric.prices.change(
            day, "12340", day[-2].date, [day[-1].date])
        with self.assertRaisesRegex(ValueError, "短い期間"):
            follow.inspect(*args)
