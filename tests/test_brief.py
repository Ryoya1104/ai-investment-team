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
        slip = SimpleNamespace(lines=lambda: ["銘柄 1111 テスト", "指値 1,000円"])
        res = SimpleNamespace(picks=[Pick("11110", "buy", 1000, 940, 60, 100), Pick("22220", "watch")],
                              slips=[slip], problems=[])
        text = render_brief(plan, res, {"22220": "見本"})
        self.assertIn("買い候補：1件", text)
        self.assertIn("2222 見本 保留／監視継続", text)
        self.assertIn("指値 1,000円", text)
        self.assertLess(len(text.splitlines()), 10)


if __name__ == "__main__":
    unittest.main()
