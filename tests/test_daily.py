import json
import tempfile
import unittest

from swing import backtest as bt
from swing.daily import apply_answers, plan_day
from swing.paper import load_records, save_record
from swing.screen import ScreenParams
from swing.synthetic import make_market


def answer_for(task, verdict="not_recommend"):
    m = task.materials[0]
    return json.dumps({
        "verdict": verdict, "summary": "テスト。",
        "evidence": [{"material_id": m.material_id, "field": m.field, "value": m.value}],
        "entry_timing": None, "expected_move": None, "exit_hint": None,
        "risks": [], "missing": [], "confidence": "low",
    }, ensure_ascii=False)


class DailyTest(unittest.TestCase):
    def setUp(self):
        self.market = make_market(n_codes=30, n_days=220)
        self.p = ScreenParams(min_avg_value=1)
        sig = bt.find_signals(self.market, self.p, "0000", "9999")
        by_date = {}
        for s in sig:
            by_date.setdefault(s.date, []).append(s)
        self.date = max(by_date, key=lambda d: len(by_date[d]))
        self.n = len(by_date[self.date])

    def test_plan_caps_and_hides_codes(self):
        plan = plan_day(self.market, self.date, self.p, cap=2)
        self.assertEqual(len(plan.record.candidates), self.n)
        self.assertEqual(sum(c.sent_to_ai for c in plan.record.candidates), min(2, self.n))
        self.assertEqual(sorted(plan.labels.values()), sorted(c.code for c in plan.record.candidates if c.sent_to_ai))
        for t in plan.tasks:
            self.assertNotIn(t.code, t.prompt)
            self.assertNotIn(t.code[:4], t.prompt)
            self.assertIn(t.label, t.prompt)
        self.assertEqual(plan.record.validate(), [])

    def test_answers_are_checked_and_recorded(self):
        plan = plan_day(self.market, self.date, self.p, cap=None)
        self.assertGreater(len(plan.tasks), 1)
        t0, t1 = plan.tasks[0], plan.tasks[1]
        bad = json.loads(answer_for(t1))
        bad["evidence"][0]["value"] = "0"
        problems = apply_answers(plan, {(t0.code, t0.ai): answer_for(t0), (t1.code, t1.ai): json.dumps(bad)})
        got = {(v.code, v.ai): v for v in plan.record.verdicts}
        self.assertTrue(got[(t0.code, t0.ai)].counted)
        self.assertFalse(got[(t1.code, t1.ai)].counted)
        self.assertTrue(problems)
        self.assertIn("形の不備", plan.record.note)
        with tempfile.TemporaryDirectory() as d:
            save_record(plan.record, d)
            self.assertEqual(load_records(d)[0], plan.record)

    def test_unreadable_answer(self):
        plan = plan_day(self.market, self.date, self.p, cap=None)
        t = plan.tasks[0]
        apply_answers(plan, {(t.code, t.ai): "推薦します"})
        v = [v for v in plan.record.verdicts if (v.code, v.ai) == (t.code, t.ai)][0]
        self.assertEqual((v.verdict, v.counted), ("insufficient", False))
