"""プログラム部分のバックテストのテスト（架空のデータ、オフライン）。"""

import io
import json
import unittest

from swing import backtest as bt
from swing.bars import Bar, bar_from_jquants, group_by_code
from swing.exits import StopRule, simulate_trailing
from swing.jquants import JQuantsClient, business_days
from swing.screen import ScreenParams, common_exclusion, is_breakout, is_trend
from swing.sizing import SizingParams, shares
from swing.synthetic import business_dates, make_market
from swing.universe import stock_codes


def bar(d, o, h, l, c, code="10000", vol=100_000):
    return Bar(d, code, o, h, l, c, vol, vol * c, o, h, l, c)


def path(prices, start="2025-01-06"):
    """(o,h,l,c) の並びから日足を作る。"""
    dates = business_dates(start, len(prices))
    return [bar(d, *p) for d, p in zip(dates, prices)]


class TestBars(unittest.TestCase):
    def test_from_jquants_uses_adjusted(self):
        row = {"Date": "2025-01-06", "Code": "72030", "O": "2000", "H": "2100", "L": "1990", "C": "2050",
               "Vo": "1000", "Va": "2050000", "AdjO": "1000", "AdjH": "1050", "AdjL": "995", "AdjC": "1025",
               "AdjFactor": "0.5"}
        b = bar_from_jquants(row)
        self.assertEqual((b.c, b.ac), (2050.0, 1025.0))
        self.assertEqual(b.value, 2050000.0)

    def test_from_jquants_skips_no_trade(self):
        self.assertIsNone(bar_from_jquants({"Date": "2025-01-06", "Code": "1", "O": "", "H": "", "L": "", "C": ""}))


class TestScreen(unittest.TestCase):
    def setUp(self):
        self.p = ScreenParams(min_avg_value=1, min_history=80)

    def rising(self, n=100, start=500.0, step=2.0):
        return path([(start + k * step, start + k * step + 3, start + k * step - 3, start + k * step + 1)
                     for k in range(n)])

    def test_trend_detected_on_steady_rise(self):
        s = self.rising()
        self.assertTrue(is_trend(s, len(s) - 1, self.p))

    def test_no_trend_on_fall(self):
        s = self.rising(step=-2.0, start=900)
        self.assertFalse(is_trend(s, len(s) - 1, self.p))

    def test_breakout_needs_new_high_and_volume(self):
        flat = [(500, 505, 495, 500)] * 79
        s = path(flat + [(500, 560, 499, 555)])
        s[-1] = Bar(s[-1].date, s[-1].code, 500, 560, 499, 555, 300_000, 555 * 300_000, 500, 560, 499, 555)
        self.assertTrue(is_breakout(s, len(s) - 1, self.p))
        s[-1] = Bar(s[-1].date, s[-1].code, 500, 560, 499, 555, 50_000, 555 * 50_000, 500, 560, 499, 555)
        self.assertFalse(is_breakout(s, len(s) - 1, self.p))

    def test_price_cap_uses_raw_price(self):
        s = self.rising(start=3100, step=1)
        self.assertEqual(common_exclusion(s, len(s) - 1, self.p), "100株で資金を超える")

    def test_short_history_excluded(self):
        s = self.rising(n=50)
        self.assertEqual(common_exclusion(s, len(s) - 1, self.p), "日足が足りない")

    def test_limit_locked_excluded(self):
        s = self.rising()
        last = s[-1]
        s[-1] = Bar(last.date, last.code, 700, 700, 700, 700, 1000, 700000, 700, 700, 700, 700)
        self.assertEqual(common_exclusion(s, len(s) - 1, self.p), "値幅制限に張り付き")


class TestExits(unittest.TestCase):
    def test_stop_hit_at_initial_stop(self):
        # 判断日、買う日（始値1000）、翌日に950を割る
        s = path([(990, 1000, 980, 1000), (1000, 1000, 990, 1000), (995, 998, 940, 945)])
        t = simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, slippage=0)
        self.assertEqual(t.reason, "stop")
        self.assertAlmostEqual(t.exit, 950.0)

    def test_stop_follows_entry_day_high(self):
        # 買った日の高値1010で、損切りは1010−50＝960に上がる
        s = path([(990, 1000, 980, 1000), (1000, 1010, 990, 1000), (995, 998, 940, 945)])
        t = simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, slippage=0)
        self.assertAlmostEqual(t.exit, 960.0)

    def test_trailing_raises_and_never_lowers(self):
        # 1000で買い、1200まで上がってから下げる。幅5%（50円）なら損切りは1150。
        s = path([(990, 1000, 980, 1000), (1000, 1010, 995, 1005), (1100, 1200, 1100, 1190),
                  (1180, 1185, 1140, 1145)])
        t = simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, slippage=0)
        self.assertEqual(t.reason, "stop")
        self.assertAlmostEqual(t.exit, 1150.0)

    def test_gap_down_fills_at_open(self):
        s = path([(990, 1000, 980, 1000), (1000, 1010, 990, 1000), (900, 910, 880, 890)])
        t = simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, slippage=0)
        self.assertEqual(t.reason, "gap")
        self.assertAlmostEqual(t.exit, 900.0)

    def test_locked_limit_down_cannot_sell(self):
        s = path([(990, 1000, 980, 1000), (1000, 1010, 990, 1000), (850, 850, 850, 850),
                  (840, 860, 820, 830)])
        t = simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, slippage=0)
        self.assertEqual(t.exit_date, s[3].date)
        self.assertAlmostEqual(t.exit, 840.0)

    def test_order_matters_on_wide_day(self):
        # 買った翌日に、高値1100・安値1040。高値が先なら損切りは1050に上がって当たる。安値が先なら当たらない。
        s = path([(990, 1000, 980, 1000), (1000, 1005, 995, 1000), (1060, 1100, 1040, 1080),
                  (1080, 1090, 1070, 1085)])
        lo = simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, order="low_first", slippage=0)
        hi = simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, order="high_first", slippage=0)
        self.assertEqual(lo.reason, "end")
        self.assertEqual(hi.reason, "stop")
        self.assertAlmostEqual(hi.exit, 1050.0)

    def test_time_exit(self):
        s = path([(1000, 1001, 999, 1000)] * 10)
        t = simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, max_days=3, slippage=0)
        self.assertEqual((t.reason, t.days), ("time", 3))


class TestSizing(unittest.TestCase):
    def test_two_percent_rule(self):
        # 損失6,000円、1株50円 → 120株 → 100株
        self.assertEqual(shares(1000, 950, 300_000, SizingParams()), 100)

    def test_too_wide_stop_gives_zero(self):
        # 1株80円の損失だと 75株 → 0株
        self.assertEqual(shares(1000, 920, 300_000, SizingParams()), 0)

    def test_cash_limit(self):
        self.assertEqual(shares(2000, 1990, 150_000, SizingParams()), 0)


class TestBacktest(unittest.TestCase):
    def test_demo_runs_end_to_end(self):
        market = make_market(n_codes=12, n_days=220)
        dates = sorted({b.date for s in market.values() for b in s})
        design, _ = bt.split_dates(dates, 0.6)
        p = ScreenParams(min_avg_value=1)
        sig = bt.find_signals(market, p, design[0], design[-1])
        self.assertTrue(sig)
        a = bt.study_screen(market, sig, market.get(bt.BENCHMARK_CODE))
        self.assertIn(20, a["by_horizon"])
        cells = bt.study_exits(market, sig, [StopRule("pct", 0.05)], [0.08])
        self.assertEqual(len(cells), 2)
        d = bt.simulate_portfolio(market, sig, StopRule("pct", 0.08), 0.08, SizingParams())
        self.assertGreaterEqual(d["max_drawdown"], 0.0)

    def test_split_keeps_order(self):
        design, check = bt.split_dates(["a", "b", "c", "d"], 0.5)
        self.assertEqual((design, check), (["a", "b"], ["c", "d"]))

    def test_signals_exclude_benchmark(self):
        market = make_market(n_codes=5, n_days=150)
        sig = bt.find_signals(market, ScreenParams(min_avg_value=1), "0000", "9999")
        self.assertNotIn(bt.BENCHMARK_CODE, {s.code for s in sig})


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestJQuants(unittest.TestCase):
    def test_pagination_and_cache(self):
        import tempfile

        pages = [{"data": [{"Code": "1"}], "pagination_key": "k"}, {"data": [{"Code": "2"}]}]
        calls = []

        def opener(req, timeout=0):
            calls.append(req.full_url)
            self.assertEqual(req.get_header("X-api-key"), "dummy")
            return FakeResp(json.dumps(pages[len(calls) - 1]).encode())

        with tempfile.TemporaryDirectory() as d:
            c = JQuantsClient(api_key="dummy", cache_dir=d, interval_sec=0, opener=opener)
            rows = c.daily_bars("2025-01-06")
            self.assertEqual([r["Code"] for r in rows], ["1", "2"])
            self.assertIn("pagination_key=k", calls[1])
            c.daily_bars("2025-01-06")  # 2回目は保存したものを読む
            self.assertEqual(len(calls), 2)

    def test_missing_key(self):
        c = JQuantsClient(api_key="", cache_dir="/nonexistent-dir-for-test", interval_sec=0)
        c.api_key = ""
        with self.assertRaises(RuntimeError):
            c._get("/x", {})

    def test_business_days_and_universe(self):
        cal = [{"Date": "2025-01-03", "HolDiv": "0"}, {"Date": "2025-01-06", "HolDiv": "1"}]
        self.assertEqual(business_days(cal), ["2025-01-06"])
        master = [{"Code": "72030", "MktNm": "プライム"}, {"Code": "13060", "MktNm": "その他"}]
        self.assertEqual(stock_codes(master), {"72030"})


if __name__ == "__main__":
    unittest.main()
