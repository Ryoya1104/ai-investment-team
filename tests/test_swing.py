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
    return Bar(d, code, o, h, l, c, vol, vol * c, o, h, l, c, vol)


def path(prices, start="2025-01-06"):
    """(o,h,l,c) の並びから日足を作る。"""
    dates = business_dates(start, len(prices))
    return [bar(d, *p) for d, p in zip(dates, prices)]


class TestBars(unittest.TestCase):
    def test_from_jquants_reads_raw_and_factor(self):
        row = {"Date": "2025-01-06", "Code": "72030", "O": "2000", "H": "2100", "L": "1990", "C": "2050",
               "Vo": "1000", "Va": "2050000", "AdjFactor": "0.5"}
        b = bar_from_jquants(row)
        self.assertEqual((b.c, b.factor, b.value), (2050.0, 0.5, 2050000.0))

    def test_readjust_split(self):
        # 3日目に1株→2株の分割（係数0.5）。分割前の値段と出来高を、分割後の基準に直す。
        rows = [
            {"Date": "2025-01-06", "Code": "1", "O": "2000", "H": "2000", "L": "2000", "C": "2000", "Vo": "100", "AdjFactor": "1"},
            {"Date": "2025-01-07", "Code": "1", "O": "2000", "H": "2000", "L": "2000", "C": "2000", "Vo": "100", "AdjFactor": "1"},
            {"Date": "2025-01-08", "Code": "1", "O": "1000", "H": "1000", "L": "1000", "C": "1000", "Vo": "200", "AdjFactor": "0.5"},
        ]
        s = group_by_code(bar_from_jquants(r) for r in rows)["1"]
        self.assertEqual([b.ac for b in s], [1000.0, 1000.0, 1000.0])
        self.assertEqual([b.av for b in s], [200.0, 200.0, 200.0])
        self.assertEqual([b.c for b in s], [2000.0, 2000.0, 1000.0])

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
        s[-1] = Bar(s[-1].date, s[-1].code, 500, 560, 499, 555, 300_000, 555 * 300_000, 500, 560, 499, 555, 300_000)
        self.assertTrue(is_breakout(s, len(s) - 1, self.p))
        s[-1] = Bar(s[-1].date, s[-1].code, 500, 560, 499, 555, 50_000, 555 * 50_000, 500, 560, 499, 555, 50_000)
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
    def test_low_first_close_hits_raised_stop(self):
        s = path([(990, 1000, 980, 1000), (1000, 1100, 990, 1050), (900, 910, 890, 900)])
        trade = simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, slippage=0)
        self.assertEqual((trade.reason, trade.exit_date, trade.exit), ("stop", s[1].date, 1050))

    def test_open_raises_stop_before_low_without_using_future_high(self):
        s = path([(990, 1000, 980, 1000), (1000, 1010, 990, 1000), (1100, 1150, 1040, 1140)])
        trade = simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, slippage=0)
        self.assertEqual((trade.reason, trade.exit_date, trade.exit), ("stop", s[2].date, 1050))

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

    def test_high_first_open_uses_previous_stop(self):
        # 前日までの損切り950。始値1000は損切りより上なので、始値では売らない。高値1100で上がった損切り1050で売る。
        s = path([(990, 1000, 980, 1000), (1000, 1000, 995, 1000), (1000, 1100, 990, 1000)])
        t = simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, order="high_first", slippage=0)
        self.assertEqual(t.reason, "stop")
        self.assertAlmostEqual(t.exit, 1050.0)

    def test_entry_below_stop_still_counts(self):
        # 10日安値の下に損切りを置いたが、翌日その下で始まった。取引を捨てずに、すぐ売れたとして数える。
        s = path([(1000, 1010, 990, 1000)] * 12 + [(900, 905, 890, 900)])
        t = simulate_trailing(s, 11, StopRule("low", 10), 0.05, slippage=0)
        self.assertIsNotNone(t)
        self.assertEqual((t.reason, t.days), ("gap", 1))

    def test_locked_limit_up_entry_not_filled(self):
        s = path([(990, 1000, 980, 1000), (1150, 1150, 1150, 1150), (1150, 1200, 1140, 1190)])
        self.assertIsNone(simulate_trailing(s, 0, StopRule("pct", 0.05), 0.05, slippage=0))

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

    def test_first_only_signals(self):
        market = make_market(n_codes=8, n_days=200)
        p = ScreenParams(min_avg_value=1)
        all_sig = bt.find_signals(market, p, "0000", "9999", first_only=False)
        first = bt.find_signals(market, p, "0000", "9999", first_only=True)
        self.assertLess(len(first), len(all_sig))
        seen = {(s.code, s.i) for s in first}
        for s in first:
            self.assertNotIn((s.code, s.i - 1), seen)

    def test_portfolio_never_holds_same_code_twice(self):
        market = make_market(n_codes=10, n_days=220)
        p = ScreenParams(min_avg_value=1)
        sig = bt.find_signals(market, p, "0000", "9999", first_only=False)
        d = bt.simulate_portfolio(market, sig, StopRule("pct", 0.08), 0.12, SizingParams(capital_yen=10_000_000))
        self.assertEqual(d["overlaps"], 0)

    def test_delisted_counted_in_forward_return(self):
        s = path([(1000, 1000, 1000, 1000)] * 5 + [(500, 500, 500, 500)])
        r, end_i = bt.forward_return(s, 0, 20, data_end="2099-01-01")
        self.assertEqual(end_i, 5)
        self.assertAlmostEqual(r, -0.5)
        self.assertIsNone(bt.forward_return(s, 0, 20, data_end=s[-1].date))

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
        import urllib.error

        def opener(req, timeout=0):
            self.assertIsNone(req.get_header("X-api-key"))  # キーがなければヘッダーを付けない
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

        c = JQuantsClient(api_key="", cache_dir="/nonexistent-dir-for-test", interval_sec=0, opener=opener)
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


class CalendarTest(unittest.TestCase):
    def test_business_days_keeps_full_and_half_days_only(self):
        from swing.jquants import business_days

        rows = [{"Date": "2026-01-01", "HolDiv": "0"}, {"Date": "2026-01-05", "HolDiv": "1"},
                {"Date": "2026-01-06", "HolDiv": "2"}, {"Date": "2026-01-12", "HolDiv": "3"}]
        self.assertEqual(business_days(rows), ["2026-01-05", "2026-01-06"])


class BenchTest(unittest.TestCase):
    def _bar(self, d, o, c):
        return Bar(d, "13060", o, max(o, c), min(o, c), c, 1, 1, o, max(o, c), min(o, c), c, 1)

    def test_bench_return_uses_open_and_close_with_gaps(self):
        bench = [self._bar("2025-01-06", 100, 101), self._bar("2025-01-08", 102, 104), self._bar("2025-01-10", 105, 110)]
        self.assertAlmostEqual(bt.bench_return(bench, "2025-01-07", "2025-01-09"), 104 / 102 - 1)
        self.assertAlmostEqual(bt.bench_return(bench, "2025-01-06", "2025-01-10"), 110 / 100 - 1)
        self.assertIsNone(bt.bench_return(bench, "2025-01-11", "2025-01-12"))
        self.assertIsNone(bt.bench_return(bench, "2025-01-09", "2025-01-09"))

    def test_exit_study_reports_excess_over_etf(self):
        market = make_market(n_codes=8, n_days=220)
        p = ScreenParams(min_avg_value=1)
        sig = bt.find_signals(market, p, "0000", "9999")
        cells = bt.study_exits(market, sig, [StopRule("pct", 0.08)], [0.08], bench=market[bt.BENCHMARK_CODE])
        s = cells[0].summary()
        self.assertIsNotNone(s["mean_excess"])
        self.assertEqual(len(cells[0].excess), len(cells[0].trades))


class Round1ChangesTest(unittest.TestCase):
    def _bar(self, c):
        return Bar("2025-01-06", "11110", c, c * 1.01, c * 0.99, c, 1e6, c * 1e6, c, c * 1.01, c * 0.99, c, 1e6)

    def test_affordability_screen(self):
        p = ScreenParams(min_history=1, min_avg_value=1, value_days=1)
        self.assertIsNone(common_exclusion([self._bar(1200)], 0, p))  # 1200×5%×100＝6,000円
        self.assertEqual(common_exclusion([self._bar(1300)], 0, p), "100株で損失の上限を超える")
        p_off = ScreenParams(min_history=1, min_avg_value=1, value_days=1, screen_stop_pct=None)
        self.assertIsNone(common_exclusion([self._bar(1300)], 0, p_off))

    def test_cap_by_viewpoint_is_deterministic_and_balanced(self):
        from swing.select import cap_by_viewpoint

        items = [("t%d" % k, ("trend",)) for k in range(20)] + [("b%d" % k, ("breakout",)) for k in range(3)]
        keep, cut = cap_by_viewpoint("2025-05-01", items, lambda x: x[1], 6, ["trend", "breakout"])
        self.assertEqual(len(keep), 6)
        self.assertEqual(len(keep) + len(cut), len(items))
        self.assertEqual(sum(1 for x in keep if x[1] == ("breakout",)), 3)
        again, _ = cap_by_viewpoint("2025-05-01", items, lambda x: x[1], 6, ["trend", "breakout"])
        self.assertEqual(keep, again)
        other, _ = cap_by_viewpoint("2025-05-02", items, lambda x: x[1], 6, ["trend", "breakout"])
        self.assertNotEqual([x[0] for x in keep], [x[0] for x in other])  # 日によって選ばれ方が変わる
        all_keep, none_cut = cap_by_viewpoint("2025-05-01", items, lambda x: x[1], None, ["trend"])
        self.assertEqual((len(all_keep), none_cut), (len(items), []))

    def test_split_dates_at(self):
        design, check = bt.split_dates_at(["2025-11-14", "2025-11-17", "2025-11-18"], "2025-11-17")
        self.assertEqual((design, check), (["2025-11-14", "2025-11-17"], ["2025-11-18"]))


class EntryTest(unittest.TestCase):
    def _bars(self, ohlc):
        out = []
        for k, (o, h, l, c) in enumerate(ohlc):
            d = f"2025-02-{k + 1:02d}"
            out.append(Bar(d, "22220", o, h, l, c, 1e5, c * 1e5, o, h, l, c, 1e5))
        return out

    def test_open_and_no_gap(self):
        from swing.entry import EntryRule, fill

        s = self._bars([(100, 101, 99, 100), (103, 104, 102, 103), (103, 104, 102, 103)])
        k, price = fill(s, 0, EntryRule("open"), slippage=0)
        self.assertEqual((k, price), (1, 103))
        self.assertIsNone(fill(s, 0, EntryRule("no_gap", 0.02)))  # 3%高く始まったので見送り
        self.assertIsNotNone(fill(s, 0, EntryRule("no_gap", 0.04)))

    def test_pullback_limit(self):
        from swing.entry import EntryRule, fill

        s = self._bars([(100, 101, 99, 100), (101, 102, 99, 101), (99, 100, 97, 98), (95, 96, 94, 95)])
        self.assertEqual(fill(s, 0, EntryRule("pullback", 0.02, 5)), (2, 98.0))  # 2日目の安値97で98の指値が約定
        self.assertEqual(fill(s, 0, EntryRule("pullback", 0.04, 5)), (3, 95))  # 始値95が指値96より下なので始値
        self.assertIsNone(fill(s, 0, EntryRule("pullback", 0.04, 2)))  # 期限内に届かない

    def test_hold_return_counts_entry_day_as_day1(self):
        from swing.entry import hold_return

        s = self._bars([(100, 101, 99, 100), (100, 101, 99, 110), (110, 121, 109, 120)])
        r, x = hold_return(s, 1, 100.0, 2, None)
        self.assertAlmostEqual(r, 0.2)
        self.assertEqual(x, 2)
        self.assertIsNone(hold_return(s, 1, 100.0, 3, s[-1].date))

    def test_study_entries_runs(self):
        from swing.entry import EntryRule, entry_profile, study_entries

        market = make_market(n_codes=8, n_days=220)
        p = ScreenParams(min_avg_value=1)
        sig = bt.find_signals(market, p, "0000", "9999")
        elig = bt.eligible_on(market, p, "0000", "9999")
        res = study_entries(market, sig, elig, market[bt.BENCHMARK_CODE], [EntryRule("open"), EntryRule("pullback", 0.02, 5)])
        self.assertGreaterEqual(res[0].filled, res[1].filled)
        self.assertIn("sig_run5", entry_profile(market, sig, elig))


class OverheatTest(unittest.TestCase):
    def test_overheated_and_signals(self):
        from swing.screen import overheated

        market = make_market(n_codes=10, n_days=220)
        base = ScreenParams(min_avg_value=1)
        strict = ScreenParams(min_avg_value=1, max_dev_sma=0.0)
        all_sig = bt.find_signals(market, base, "0000", "9999")
        kept = bt.find_signals(market, strict, "0000", "9999")
        self.assertLessEqual(len(kept), len(all_sig))
        for s in kept:
            self.assertFalse(overheated(market[s.code], s.i, strict))
        self.assertTrue({(s.code, s.i) for s in kept} <= {(s.code, s.i) for s in all_sig})  # 拾い直さない

    def test_bucket_study_counts(self):
        market = make_market(n_codes=8, n_days=220)
        p = ScreenParams(min_avg_value=1)
        sig = bt.find_signals(market, p, "0000", "9999")
        rows = bt.bucket_study(market, sig, market[bt.BENCHMARK_CODE], bt.run_up(5), [0.0, 0.05])
        self.assertEqual(len(rows), 3)
        self.assertLessEqual(sum(r["summary"].n for r in rows), len(sig))


class RunnerFlagTest(unittest.TestCase):
    def test_max_dev_flag_reaches_render(self):
        import tempfile

        import run_backtest

        with tempfile.TemporaryDirectory() as d:
            out = f"{d}/x.md"
            run_backtest.main(["--demo", "--max-dev-sma", "0.15", "--out", out])
            text = open(out, encoding="utf-8").read()
        self.assertIn("25日線より15%以上高い銘柄を外す", text)
