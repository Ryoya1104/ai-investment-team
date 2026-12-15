import tempfile
import unittest

from swing import backtest as bt
from swing.bars import Bar
from swing.paper import Candidate, DayRecord, Pick, Verdict, load_records, render_ifd, save_record, score, score_ifd, simulate_ifd
from swing.screen import ScreenParams
from swing.synthetic import make_market


def bars(rows, factors=None):
    out = []
    for k, (o, h, l, c) in enumerate(rows):
        f = (factors or {}).get(k, 1.0)
        out.append(Bar(f"2026-01-{k + 5:02d}", "33330", o, h, l, c, 1e5, c * 1e5, o, h, l, c, 1e5, f))
    return out


class PaperRecordTest(unittest.TestCase):
    def test_save_and_load_roundtrip(self):
        rec = DayRecord("2026-01-05", [Candidate("33330", ["trend"], 0.03)],
                        [Verdict("33330", "trend", "recommend")], [Pick("33330", "buy", 1000, 950, 50, 100)])
        with tempfile.TemporaryDirectory() as d:
            save_record(rec, d)
            back = load_records(d)
        self.assertEqual(back[0], rec)

    def test_first_verdict_preserved_on_rerun(self):
        rec = DayRecord("2026-01-05", [Candidate("33330", ["trend"])],
                        [Verdict("33330", "trend", "not_recommend")])
        with tempfile.TemporaryDirectory() as folder:
            first = save_record(rec, folder)
            self.assertEqual(first, save_record(rec, folder))
            rec.verdicts[0].verdict = "recommend"
            with self.assertRaisesRegex(ValueError, "既存"):
                save_record(rec, folder)
            self.assertEqual(load_records(folder)[0].verdicts[0].verdict, "not_recommend")

    def test_ambiguous_or_duplicate_decisions(self):
        rec = DayRecord("2026-01-05", [Candidate("33330", ["trend"])],
                        [Verdict("33330", "trend", "recommend"), Verdict("33330", "breakout", "insufficient")])
        self.assertEqual(rec.validate(), [])
        rec.verdicts.append(Verdict("33330", "trend", "not_recommend"))
        self.assertTrue(rec.validate())
        rec.verdicts.pop()
        rec.picks = [Pick("33330", "watch"), Pick("33330", "skip")]
        self.assertTrue(rec.validate())

    def test_noncanonical_or_invalid_day_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            for day in ("2026-02-30", "20260105", "other"):
                with self.assertRaises(ValueError):
                    save_record(DayRecord(day), folder)

    def test_validate_blocks_pick_without_recommendation(self):
        rec = DayRecord("2026-01-05", [Candidate("33330", ["trend"])],
                        [Verdict("33330", "trend", "not_recommend")], [Pick("33330", "buy")])
        self.assertTrue(rec.validate())
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
            save_record(rec, d)

    def test_validate_catches_bad_records(self):
        dup = DayRecord("2026-01-05", [Candidate("33330", ["trend"]), Candidate("33330", ["breakout"])])
        self.assertTrue(dup.validate())
        unseen = DayRecord("2026-01-05", [Candidate("33330", ["trend"], sent_to_ai=False)],
                           [Verdict("33330", "trend", "recommend")])
        self.assertTrue(unseen.validate())
        bad_ai = DayRecord("2026-01-05", [Candidate("33330", ["trend"])], [Verdict("33330", "chart", "recommend")])
        self.assertTrue(bad_ai.validate())
        ok = [Candidate("33330", ["trend"])], [Verdict("33330", "trend", "recommend")]
        self.assertTrue(DayRecord("2026-01-05", *ok, [Pick("33330", "buy")]).validate())  # 注文票の値がない
        self.assertTrue(DayRecord("2026-01-05", *ok, [Pick("33330", "buy", 1000, 1000, 50)]).validate())  # 損切り≧指値
        self.assertEqual(DayRecord("2026-01-05", *ok, [Pick("33330", "watch")]).validate(), [])

    def test_load_rejects_filename_date_mismatch(self):
        rec = DayRecord("2026-01-05", [Candidate("33330", ["trend"])])
        with tempfile.TemporaryDirectory() as d:
            f = save_record(rec, d)
            f.rename(f.with_name("2026-01-06.json"))
            with self.assertRaises(ValueError):
                load_records(d)

    def test_uncounted_recommendation_is_not_a_recommendation(self):
        rec = DayRecord("2026-01-05", [Candidate("33330", ["trend"])],
                        [Verdict("33330", "trend", "recommend", counted=False)])
        self.assertEqual(rec.recommended_codes(), set())


class SimulateIfdTest(unittest.TestCase):
    def test_low_first_close_hits_raised_stop(self):
        s = bars([(990, 1000, 980, 1000), (1000, 1100, 990, 1050), (900, 910, 890, 900)])
        trade = simulate_ifd(s, 0, 1000, 950, 50)
        self.assertEqual((trade.reason, trade.exit_date, trade.exit_price), ("stop", s[1].date, 1050))

    def test_open_raises_stop_before_low_without_using_future_high(self):
        s = bars([(990, 1000, 980, 1000), (1000, 1010, 990, 1000), (1100, 1150, 1040, 1140)])
        trade = simulate_ifd(s, 0, 1000, 950, 50)
        self.assertEqual((trade.reason, trade.exit_date, trade.exit_price), ("stop", s[2].date, 1050))

    def test_not_filled_when_low_above_limit(self):
        s = bars([(1000, 1010, 990, 1000), (1020, 1030, 1010, 1025)])
        self.assertFalse(simulate_ifd(s, 0, 1000, 950, 50).filled)

    def test_fill_at_open_when_open_below_limit_then_trailing_stop(self):
        s = bars([(1000, 1010, 990, 1000), (990, 1000, 985, 995), (1000, 1100, 995, 1090), (1080, 1085, 1040, 1045)])
        r = simulate_ifd(s, 0, 1000, 950, 50)
        self.assertEqual((r.fill_price, r.fill_date), (990, s[1].date))
        self.assertEqual((r.exit_price, r.reason, r.exit_date), (1050, "stop", s[3].date))  # 高値1100−50

    def test_gap_down_through_stop(self):
        s = bars([(1000, 1010, 990, 1000), (1000, 1005, 970, 980), (930, 940, 920, 925)])
        r = simulate_ifd(s, 0, 1000, 950, 50)
        self.assertEqual((r.exit_price, r.reason), (930, "gap"))

    def test_split_during_hold_is_not_a_crash(self):
        # 3日目に1:2の分割。分割前の値段の損切り（950）と比べず、前日の終値で区切る
        s = bars([(1000, 1010, 990, 1000), (1000, 1010, 980, 1005), (505, 510, 500, 508)], {2: 0.5})
        r = simulate_ifd(s, 0, 1000, 950, 50)
        self.assertEqual((r.reason, r.exit_price, r.exit_date), ("split", 1005, s[1].date))

    def test_cannot_sell_on_locked_limit_down(self):
        # 3日目はストップ安に張り付き（高値＝安値）。売れずに、4日目の始値で売る
        s = bars([(1000, 1010, 990, 1000), (1000, 1005, 970, 980), (900, 900, 900, 900), (850, 870, 840, 860)])
        r = simulate_ifd(s, 0, 1000, 950, 50)
        self.assertEqual((r.reason, r.exit_price, r.exit_date), ("gap", 850, s[3].date))

    def test_fill_day_high_before_fill_does_not_raise_stop(self):
        # 始値1010（指値1000より上）。高値1100は買う前かもしれないので、その日の損切りは上げない
        s = bars([(1000, 1010, 990, 1000), (1010, 1100, 995, 1000), (1000, 1010, 990, 1005)])
        for order in ("low_first", "high_first"):
            r = simulate_ifd(s, 0, 1000, 950, 50, order)
            self.assertEqual((r.fill_price, r.reason), (1000, "open"), order)

    def test_bad_order_raises(self):
        s = bars([(1000, 1010, 990, 1000), (990, 1000, 985, 995)])
        with self.assertRaises(ValueError):
            simulate_ifd(s, 0, 1000, 950, 50, "random")

    def test_still_open_at_end(self):
        s = bars([(1000, 1010, 990, 1000), (1000, 1010, 980, 1005), (1005, 1020, 1000, 1015)])
        r = simulate_ifd(s, 0, 1000, 950, 50)
        self.assertEqual(r.reason, "open")


class ScoreTest(unittest.TestCase):
    def test_groups_are_filled(self):
        market = make_market(n_codes=10, n_days=220)
        p = ScreenParams(min_avg_value=1)
        sig = bt.find_signals(market, p, "0000", "9999")
        elig = bt.eligible_on(market, p, "0000", "9999")
        recs = {}
        for k, s in enumerate(sig):
            rec = recs.setdefault(s.date, DayRecord(s.date))
            rec.candidates.append(Candidate(s.code, list(s.viewpoints), 0.2 if k % 3 == 0 else 0.02, sent_to_ai=k % 4 != 0))
            if k % 4 != 0:
                rec.verdicts.append(Verdict(s.code, "trend", "recommend" if k % 2 else "not_recommend"))
        out = score(market, list(recs.values()), elig)
        self.assertGreater(out["AIなしのルール（候補すべて）"].n, 0)
        self.assertLess(out["25日線から離れすぎを除いた候補"].n, out["AIなしのルール（候補すべて）"].n)
        n_split = out["AIに見せなかった（くじで外れ）"].n + out["AIが推薦した"].n + out["AIが推薦しなかった"].n
        self.assertEqual(n_split, out["AIなしのルール（候補すべて）"].n)
        self.assertGreater(out["くじ引き（同じ日）"].n, 0)

    def test_draws_do_not_shift_when_other_days_change(self):
        market = make_market(n_codes=10, n_days=220)
        p = ScreenParams(min_avg_value=1)
        sig = bt.find_signals(market, p, "0000", "9999")
        elig = bt.eligible_on(market, p, "0000", "9999")
        recs = {}
        for s in sig:
            recs.setdefault(s.date, DayRecord(s.date)).candidates.append(Candidate(s.code, list(s.viewpoints)))
        days = sorted(recs)
        last = score(market, [recs[days[-5]]], elig)["くじ引き（同じ日）"]
        both = score(market, [recs[days[0]], recs[days[-5]]], elig)["くじ引き（同じ日）"]
        first = score(market, [recs[days[0]]], elig)["くじ引き（同じ日）"]
        self.assertAlmostEqual(both.mean * both.n, first.mean * first.n + last.mean * last.n)

    def test_missing_benchmark_raises(self):
        market = make_market(n_codes=3, n_days=120)
        del market["13060"]
        with self.assertRaises(ValueError):
            score(market, [])


class ScoreIfdTest(unittest.TestCase):
    def test_buy_picks_are_simulated(self):
        s = bars([(1000, 1010, 990, 1000), (990, 1000, 985, 995), (1000, 1100, 995, 1090), (1080, 1085, 1040, 1045)])
        rec = DayRecord(s[0].date, [Candidate("33330", ["trend"])], [Verdict("33330", "trend", "recommend")],
                        [Pick("33330", "buy", 1000, 950, 50, 100)])
        out = score_ifd({"33330": s}, [rec])
        self.assertEqual([(r.reason, r.exit_price) for r in out], [("stop", 1050)])
        self.assertIn("売り終えた 1件", render_ifd(out))
