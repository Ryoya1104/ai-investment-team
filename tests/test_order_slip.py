import unittest

from swing.order_slip import make_slip, round_down, round_up, tick
from swing.sizing import SizingParams


class OrderSlipTest(unittest.TestCase):
    def test_tick_table(self):
        self.assertEqual(tick(999), 1)
        self.assertEqual(tick(3000), 1)
        self.assertEqual(tick(3001), 5)
        self.assertEqual(tick(30001), 50)

    def test_rounding_directions(self):
        self.assertEqual(round_down(1000.7), 1000)
        self.assertEqual(round_up(950.2), 951)
        self.assertEqual(round_up(2999.5), 3000)
        self.assertEqual(round_up(3001), 3005)
        self.assertEqual(round_down(3004), 3000)

    def test_slip_keeps_loss_within_limit(self):
        slip = make_slip("12340", "テスト", limit=1000.7, stop=949.6, trail_width=50.9, cash_yen=300_000)
        self.assertEqual((slip.code, slip.limit, slip.stop, slip.trail_width), ("1234", 1000, 950, 50))
        self.assertEqual(slip.trail_start, 1000)
        self.assertEqual(slip.shares, 100)  # 6,000円 ÷ 50円 = 120株 → 100株
        self.assertLessEqual(slip.max_loss_yen, 300_000 * 0.02)
        text = "\n".join(slip.lines())
        self.assertIn("指値 1,000円", text)
        self.assertIn("950円以下になったら成行で売る", text)

    def test_trail_width_uses_the_stock_price_tick(self):
        # 4,000円台の刻みは5円。幅37円は35円にする
        slip = make_slip("12340", "テスト", limit=4000, stop=3990, trail_width=37, cash_yen=3_000_000)
        self.assertEqual(slip.trail_width, 35)

    def test_slip_rejects_unaffordable_or_bad_stop(self):
        self.assertIsNone(make_slip("12340", "x", 1000, 1000, 50, 300_000))  # 損切りが指値以上
        self.assertIsNone(make_slip("12340", "x", 1000, 900, 50, 300_000))  # 100株で1万円の損 > 6,000円
        self.assertIsNone(make_slip("12340", "x", 1000, 950, 50, 50_000))  # お金が足りない
        self.assertIsNotNone(make_slip("12340", "x", 1000, 950, 50, 300_000, SizingParams()))
