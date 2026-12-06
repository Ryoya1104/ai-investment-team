import json
import unittest

from swing import backtest as bt
from swing.analyst import REQUIRED
from swing.daily import apply_answers, plan_day
from swing.lead import apply_lead, build_lead_prompt, build_sheets
from swing.screen import ScreenParams
from swing.synthetic import make_market


def recommend_for(task):
    cites = [{"material_id": m.material_id, "field": m.field, "value": m.value}
             for m in task.materials if m.field in REQUIRED[task.ai]]
    return json.dumps({
        "verdict": "recommend", "summary": "テスト。", "evidence": cites,
        "entry_timing": {"ok_now": True, "evidence": []},
        "expected_move": {"direction": "up", "min_days": 5, "max_days": 20},
        "exit_hint": {"type": "indicator", "condition": "終値で短い線を割る", "price": None, "evidence": []},
        "risks": [], "missing": [], "confidence": "mid",
    }, ensure_ascii=False)


class LeadTest(unittest.TestCase):
    def setUp(self):
        self.market = make_market(n_codes=30, n_days=220)
        p = ScreenParams(min_avg_value=1)
        sig = bt.find_signals(self.market, p, "0000", "9999")
        by_date = {}
        for s in sig:
            by_date.setdefault(s.date, []).append(s)
        date = max(by_date, key=lambda d: len(by_date[d]))
        self.plan = plan_day(self.market, date, p, cap=None)
        self.answers = {(t.code, t.ai): recommend_for(t) for t in self.plan.tasks}
        self.assertEqual(apply_answers(self.plan, self.answers), [])
        self.sheets = build_sheets(self.plan, self.answers, self.market)

    def test_sheets_hide_codes(self):
        self.assertTrue(self.sheets)
        text = build_lead_prompt(self.plan.date, self.sheets)
        for s in self.sheets:
            self.assertIn(s.label, text)
            self.assertNotIn(s.code[:4], text)
            self.assertLess(s.stop, s.close)

    def test_only_recommended_stocks_reach_lead(self):
        t = self.plan.tasks[0]
        answers = {k: v for k, v in self.answers.items() if k[0] != t.code}
        self.plan.record.verdicts.clear()
        apply_answers(self.plan, answers)
        self.assertNotIn(t.code, {s.code for s in build_sheets(self.plan, answers, self.market)})

    def test_buy_makes_slip_and_valid_record(self):
        s = self.sheets[0]
        ans = json.dumps({"picks": [{"label": s.label, "category": "buy", "reason": "テスト。", "limit": s.close,
                                     "hold_days": "10-20", "condition": None, "confidence": "mid"}]})
        res = apply_lead(ans, self.sheets)
        self.plan.record.picks = res.picks
        self.assertEqual(self.plan.record.validate(), [])
        self.assertEqual(len(res.picks), len(self.sheets))  # 答えになかった銘柄は見送りで記録する
        buy = [p for p in res.picks if p.code == s.code][0]
        if res.slips:
            self.assertEqual(buy.category, "buy")
            self.assertLessEqual((buy.limit - buy.stop) * buy.shares, 6000)
        else:
            self.assertEqual(buy.category, "watch")

    def test_bad_limit_and_unreadable(self):
        s = self.sheets[0]
        ans = json.dumps({"picks": [{"label": s.label, "category": "buy", "limit": s.close * 2}]})
        res = apply_lead(ans, self.sheets)
        self.assertEqual(res.picks[0].category, "watch")
        self.assertIn("指値", res.rows[0]["note"])
        res = apply_lead("買います", self.sheets)
        self.assertTrue(res.problems)
        self.assertTrue(all(p.category == "skip" for p in res.picks))

    def test_no_sheets_no_answer(self):
        res = apply_lead(None, [])
        self.assertEqual((res.picks, res.problems), ([], []))

    def test_position_limit(self):
        picks = [{"label": s.label, "category": "buy", "limit": s.close} for s in self.sheets]
        res = apply_lead(json.dumps({"picks": picks}), self.sheets, holdings=2)
        self.assertFalse(any(p.category == "buy" for p in res.picks))

    def test_position_limit_conditional(self):
        # 枠がいっぱいなら、条件付き買いでも注文票を作らない（判断の試しで見つけた抜け）
        picks = [{"label": s.label, "category": "conditional_buy", "limit": s.close, "condition": "x"} for s in self.sheets]
        res = apply_lead(json.dumps({"picks": picks}), self.sheets, holdings=2)
        self.assertEqual(res.slips, [])
        self.assertFalse(any(p.category == "conditional_buy" for p in res.picks))


if __name__ == "__main__":
    unittest.main()
