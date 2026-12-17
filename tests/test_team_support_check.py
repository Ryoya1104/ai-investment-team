from dataclasses import replace
from datetime import date, timedelta
import unittest

from swing.forward import digest
import team_support_check as check
from tests.test_team_prices import bar


def rising():
    # 最後に直前60日の高値を超えても、直近5日の平均が25日前の5日間より低い系列。
    prices = [100]*76 + [40]*23 + [101]
    start = date(2026, 1, 1)
    bars = [bar((start+timedelta(days=i)).isoformat(), "12340", p, p) for i, p in enumerate(prices)]
    signs = check.team_issue_path.signals(bars, len(bars)-1, {"trend", "breakout"})
    return bars, dict(signs=signs)


def sample(case):
    label = "S01"
    first = dict(強気="B1", 専門={"trend": dict(根拠="T1")}, 弱気=dict(主な反証="T2"),
                 再応答=dict(応答対象="T2", 応答="仮説維持", 追加根拠="T1"))
    topic = dict(強気="B1", 論点=dict(T2="平均線の並び", T3="短期線の傾き"),
                 根拠資料=check.ex.observations(case))
    ans = dict(rows={label: dict(評価="判断保留", 根拠="留保")}, priority="留保")
    turns = {k: ans for k in ("original", *check.debate.ARMS)}
    rounds = {}
    for k in ("own", "opponent", "control", "after", "response"):
        rounds[k] = {"S01_"+a: dict(応答="限定的・T1") if k == "response" else dict(影響="裏付け不足")
                     for a in topic["論点"]}
    topics = {label: topic}
    data = dict(cases={label: case}, team={label: first}, topics=topics, rounds=rounds, initial=ans)
    return data, dict(topics=topics, rounds=rounds, turns=turns, rows={label: {}})


class SupportTest(unittest.TestCase):
    def test_high_implies_close_not_slope(self):
        bars, case = rising()
        item = check.verify_bars(bars, "12340", bars[-1].date, case)
        self.assertEqual(item["close"], 101)
        self.assertEqual(item["high"], 100)
        self.assertAlmostEqual(item["mean"], (100+23*40+101)/25)
        self.assertEqual([case["signs"][k] for k in ("B1", "T1", "T2", "T3")], [1, 1, -1, -1])
        self.assertEqual(check.category("B1", "T2", "T1"), "implied")
        self.assertEqual(check.category("B1", "T2", "T3"), "averages")
        self.assertEqual(check.category("B1", "B2", "T5"), "volume")
        self.assertEqual(check.category("B1", "F2", "F4"), "financial")
        self.assertNotEqual(check.category("T1", "B3", "B1"), "implied")

    def test_two_questions_one_ticker_and_initial_separate(self):
        bars, case = rising()
        data, result = sample(case)
        day = bars[-1].date
        spec = dict(date=day, subjects=digest(data))
        rows = {"S01": dict(name="例", code="12340", research=dict(signals=case["signs"]))}
        result.update(state="complete", date=day, protocol=digest(spec))
        record = check.audit(day, rows, (spec, data), result, {"12340": bars})
        counts = check.analyze({day: record})
        self.assertEqual([x["uses"] for x in record["items"]], [1, 2, 2])
        self.assertEqual(counts["initial"]["implied"], 1)
        self.assertEqual(counts["dialogue"]["implied"], 2)
        self.assertEqual(counts["dialogue"]["companies"], 1)
        self.assertEqual(counts["dialogue"]["repeated"], 2)
        self.assertEqual(record["items"][1]["specialists"], ["trend"])
        with self.assertRaises(ValueError):
            check.links("S01", data, result, None)
        result["topics"]["S01"]["根拠資料"]["T1"] = "別の資料"
        with self.assertRaises(ValueError):
            check.links("S01", data, result, True)

    def test_cannot_use_tomorrow_or_another_code(self):
        bars, case = rising()
        day = bars[-1].date
        for rows in (bars[:-1], bars+[bars[-1]], [*bars[:-1], replace(bars[-1], code="other")],
                     [*bars[:-1], replace(bars[-1], h=50)], [*bars[:-1], replace(bars[-1], factor=2)]):
            with self.assertRaises(ValueError):
                check.verify_bars(rows, "12340", day, case)
        case["signs"]["T1"] *= -1
        with self.assertRaises(ValueError):
            check.verify_bars(bars, "12340", day, case)

    def test_no_targets_no_observations(self):
        day = "2024-04-01"
        spec = dict(date=day, initial="no_candidates", subjects=digest({}))
        data = check.audit(day, {}, (spec, {}), dict(state="not_applicable"), {})
        self.assertEqual(check.analyze({day: data})["initial"]["total"], 0)
