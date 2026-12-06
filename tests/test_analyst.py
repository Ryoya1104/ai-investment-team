import unittest

from swing.analyst import build_prompt, check_answer, parse_answer
from swing.bars import Bar
from swing.materials import breakout_materials, render_materials, trend_materials
from swing.synthetic import make_market


def line(n, start=100.0, step=1.0):
    out = []
    for k in range(n):
        c = start + step * k
        out.append(Bar(f"d{k:04d}", "33330", c, c + 1, c - 1, c, 1000 + k, c * 1000, c, c + 1, c - 1, c, 1000 + k))
    return out


def cite(ms, field):
    m = next(x for x in ms if x.field == field)
    return {"material_id": m.material_id, "field": m.field, "value": m.value}


class MaterialsTest(unittest.TestCase):
    def test_trend_needs_about_95_days(self):
        s = line(120)
        self.assertIsNone(trend_materials(s, 93))  # 20日前の75日線が作れない
        ms = trend_materials(s, 119)
        self.assertIsNotNone(ms)
        d = {m.field: m.value for m in ms}
        self.assertEqual(d["close"], "219.0")
        self.assertEqual(d["sma_short_above_long"], "true")
        self.assertEqual(d["days_above_sma_short"], "96")  # 25日線ができた日から、ずっと上
        self.assertEqual(d["up_down_volume_ratio"], "na")  # 下げた日がない
        self.assertEqual(d["swing_highs_rising"], "too_few")  # まっすぐ上がると山ができない
        self.assertTrue(all(isinstance(m.value, str) for m in ms))

    def test_breakout_values(self):
        s = line(80)
        ms = breakout_materials(s, 79)
        d = {m.field: m.value for m in ms}
        self.assertEqual(d["prior_high"], "179.0")  # 前日までの60日の高値（調整後）
        self.assertEqual(d["breakout_pct"], "0.00")
        self.assertEqual(d["close_position"], "0.50")
        self.assertIn("dev_sma_short_pct", d)
        self.assertIn("ret_pct", d)

    def test_synthetic_market_runs(self):
        market = make_market(n_codes=5, n_days=200)
        for code, s in market.items():
            self.assertIsNotNone(trend_materials(s, 199), code)
            self.assertIsNotNone(breakout_materials(s, 199), code)


class AnswerCheckTest(unittest.TestCase):
    def setUp(self):
        self.ms = trend_materials(line(120), 119)

    def good(self):
        ms = self.ms
        return {
            "verdict": "recommend",
            "summary": "上向きの流れが続いている。",
            "evidence": [cite(ms, f) for f in ("close", "sma_short", "sma_long", "sma_short_above_long", "sma_short_slope_pct")],
            "entry_timing": {"ok_now": True, "evidence": [cite(ms, "close")]},
            "expected_move": {"direction": "up", "min_days": 5, "max_days": 20},
            "exit_hint": {"type": "price", "condition": "直近の安値を終値で下回る", "price": 208.0, "evidence": [cite(ms, "recent_low")]},
            "risks": [{"text": "25日線から離れている", "evidence": [cite(ms, "dev_sma_short_pct")]}],
            "missing": [],
            "confidence": "mid",
        }

    def test_good_answer_passes(self):
        self.assertEqual(check_answer(self.good(), self.ms, "trend"), [])

    def test_changed_value_fails(self):
        a = self.good()
        a["evidence"][0] = dict(a["evidence"][0], value="219")
        self.assertTrue(check_answer(a, self.ms, "trend"))
        a["evidence"][0] = dict(a["evidence"][0], value=219.0)
        self.assertTrue(check_answer(a, self.ms, "trend"))

    def test_missing_required_fails(self):
        a = self.good()
        a["evidence"] = a["evidence"][:2]
        self.assertTrue(any("必ず引用" in e for e in check_answer(a, self.ms, "trend")))

    def test_confidence_must_be_last(self):
        a = self.good()
        a = {"confidence": a.pop("confidence"), **a}
        self.assertTrue(check_answer(a, self.ms, "trend"))

    def test_exit_price_needs_evidence(self):
        a = self.good()
        del a["exit_hint"]["evidence"]
        self.assertTrue(check_answer(a, self.ms, "trend"))

    def test_insufficient_needs_missing(self):
        a = {"verdict": "insufficient", "summary": "資料が食い違う。", "evidence": [], "entry_timing": None, "expected_move": None,
             "exit_hint": None, "risks": [], "missing": [], "confidence": "low"}
        self.assertTrue(check_answer(a, self.ms, "trend"))
        a["missing"] = ["出来高の資料が足りない"]
        self.assertEqual(check_answer(a, self.ms, "trend"), [])

    def test_not_recommend_shapes_are_checked_when_written(self):
        a = self.good()
        a["verdict"] = "not_recommend"
        a["expected_move"] = {"direction": "flat", "min_days": 0, "max_days": 0}
        self.assertEqual(check_answer(a, self.ms, "trend"), [])
        a["entry_timing"] = "翌朝は分からない"  # 文で書いた
        self.assertTrue(check_answer(a, self.ms, "trend"))
        b = self.good()
        b["risks"] = ["上がりすぎ（P4 dev_sma_short_pct 2.94）"]  # 引用の形でない
        self.assertTrue(check_answer(b, self.ms, "trend"))
        c = self.good()
        del c["missing"]
        self.assertTrue(check_answer(c, self.ms, "trend"))

    def test_parse_answer_with_fence(self):
        self.assertEqual(parse_answer('```json\n{"verdict": "not_recommend"}\n```'), {"verdict": "not_recommend"})
        self.assertIsNone(parse_answer("推薦します"))


class PromptTest(unittest.TestCase):
    def test_prompt_has_materials_and_required(self):
        ms = breakout_materials(line(80), 79)
        text = build_prompt("breakout", "S07", "2026-12-07 15:45", render_materials(ms, "2026-12-07 15:45"))
        self.assertIn("「ブレイクアウト」", text)
        self.assertIn("prior_high, high_n, volume_ratio", text)
        self.assertIn("B1 | prior_high | 179.0 | 2026-12-07 15:45 | 日足", text)
        self.assertIn("突破したことだけを推薦の理由にしない", text)
        self.assertIn('"entry_timing": {"ok_now"', text)  # 答えの形を見せる
        self.assertNotIn("{required}", text)
        self.assertNotIn("15%", text)  # 上がりすぎの線引きは書かない
