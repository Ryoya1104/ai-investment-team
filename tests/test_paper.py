import tempfile
import unittest

from swing import backtest as bt
from swing.bars import Bar
from swing.paper import Candidate, DayRecord, Pick, Verdict, load_records, save_record, score, simulate_ifd
from swing.screen import ScreenParams
from swing.synthetic import make_market


def bars(rows):
    out = []
    for k, (o, h, l, c) in enumerate(rows):
        out.append(Bar(f"2026-01-{k + 5:02d}", "33330", o, h, l, c, 1e5, c * 1e5, o, h, l, c, 1e5))
    return out


class PaperRecordTest(unittest.TestCase):
    def test_save_and_load_roundtrip(self):
        rec = DayRecord("2026-01-05", [Candidate("33330", ["trend"], 0.03)],
                        [Verdict("33330", "trend", "recommend")], [Pick("33330", "buy", 1000, 950, 50, 100)])
        with tempfile.TemporaryDirectory() as d:
            save_record(rec, d)
            back = load_records(d)
        self.assertEqual(back[0], rec)

    def test_validate_blocks_pick_without_recommendation(self):
        rec = DayRecord("2026-01-05", [Candidate("33330", ["trend"])],
                        [Verdict("33330", "trend", "not_recommend")], [Pick("33330", "buy")])
        self.assertTrue(rec.validate())
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
            save_record(rec, d)

    def test_uncounted_recommendation_is_not_a_recommendation(self):
        rec = DayRecord("2026-01-05", [Candidate("33330", ["trend"])],
                        [Verdict("33330", "trend", "recommend", counted=False)])
        self.assertEqual(rec.recommended_codes(), set())


class SimulateIfdTest(unittest.TestCase):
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
