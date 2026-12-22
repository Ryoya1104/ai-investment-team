import unittest
from types import SimpleNamespace

from rehearse_day import render_brief
from swing.paper import Pick


class BriefTest(unittest.TestCase):
    def test_no_picks(self):
        plan = SimpleNamespace(date="2026-09-11")
        res = SimpleNamespace(picks=[], slips=[], problems=[])
        text = render_brief(plan, res, {})
        self.assertIn("2026-09-11", text)
        self.assertIn("予行演習", text)
        self.assertIn("なし", text)

    def test_buy_with_slip_and_watch(self):
        plan = SimpleNamespace(date="2026-09-11")
        slip = SimpleNamespace(code="1111", lines=lambda: ["銘柄 1111 テスト", "指値 1,000円"])
        res = SimpleNamespace(picks=[Pick("11110", "buy", 1000, 940, 60, 100), Pick("22220", "watch")],
                              slips=[slip], problems=[])
        text = render_brief(plan, res, {"22220": "見本"})
        self.assertIn("買い候補：1件", text)
        self.assertIn("2222 見本 保留／監視継続", text)
        self.assertIn("指値 1,000円", text)
        self.assertLess(len(text.splitlines()), 10)


if __name__ == "__main__":
    unittest.main()


class ConditionalTest(unittest.TestCase):
    def test_conditional_slip_is_listed_apart_and_age_label(self):
        from rehearse_day import data_age
        plan = SimpleNamespace(date="2026-12-22")
        slip = SimpleNamespace(code="4293", lines=lambda: ["■ 4293"])
        res = SimpleNamespace(picks=[Pick("42930", "conditional_buy", 500, 466, 56, 100)], slips=[slip], problems=[],
                              rows=[{"code": "42930", "condition": "短い線が長い線を上回る"}])
        text = render_brief(plan, res, {})
        self.assertIn("条件付き 4293：短い線が長い線を上回る（満たすまで入れない）", text)
        self.assertNotIn("■ 4293", text)
        self.assertEqual(data_age("2026-12-22", "2026-12-22"), "当日のデータ")
        self.assertEqual(data_age("2026-09-11", "2026-12-06"), "86日前のデータ")
