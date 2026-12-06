import unittest

from swing.account import red_flags, render, simulate_account
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.paper import Candidate, DayRecord, Pick, Verdict


def series(code, closes, lows=None):
    out = []
    for k, c in enumerate(closes):
        lo = (lows or {}).get(k, c - 5)
        out.append(Bar(f"2026-01-{k + 5:02d}", code, c, c + 5, lo, c, 1e5, c * 1e5, c, c + 5, lo, c, 1e5, 1.0))
    return out


def day(k):
    return f"2026-01-{k + 5:02d}"


def buy_record(k, code, limit, stop, width, shares, rec=True):
    v = "recommend" if rec else "not_recommend"
    picks = [Pick(code, "buy", limit, stop, width, shares)] if rec else []
    return DayRecord(day(k), [Candidate(code, ["trend"])], [Verdict(code, "trend", v)], picks)


class AccountTest(unittest.TestCase):
    def setUp(self):
        self.etf = series(BENCHMARK_CODE, [100] * 10)

    def test_stop_loss_reduces_account_and_counts_drawdown(self):
        # 1日目に1000円で買い、3日目に安値が損切り940を割る → 6,000円の損
        a = series("11110", [1000, 1000, 990, 990, 930, 930, 930, 930, 930, 930], lows={3: 900})
        recs = [buy_record(0, "11110", 1000, 940, 100, 100)] + [DayRecord(day(k)) for k in range(1, 10)]
        acct = simulate_account({BENCHMARK_CODE: self.etf, "11110": a}, recs)
        self.assertEqual(len(acct.trades), 1)
        self.assertEqual(acct.trades[0].pnl, -6000)
        self.assertAlmostEqual(acct.last, 294_000)
        self.assertAlmostEqual(acct.max_drawdown, 0.02)
        rf = red_flags({BENCHMARK_CODE: self.etf, "11110": a}, recs, acct)
        self.assertEqual(rf.missing_days, [])
        self.assertNotIn("③ 模擬口座が−10%より深く下がった", rf.flags)

    def test_position_limit_and_one_new_buy_per_day(self):
        codes = ["11110", "22220", "33330", "44440"]
        by = {BENCHMARK_CODE: self.etf, **{c: series(c, [500] * 10) for c in codes}}
        r0 = DayRecord(day(0), [Candidate(c, ["trend"]) for c in codes[:2]],
                       [Verdict(c, "trend", "recommend") for c in codes[:2]],
                       [Pick(c, "buy", 500, 450, 50, 100) for c in codes[:2]])
        r1 = buy_record(1, "33330", 500, 450, 50, 100)
        r2 = buy_record(2, "44440", 500, 450, 50, 100)
        acct = simulate_account(by, [r0, r1, r2])
        self.assertEqual([t.code for t in acct.trades], ["11110", "33330"])
        reasons = [s[2] for s in acct.skipped]
        self.assertEqual(reasons, ["1日に新しく買う数の上限", "持てる数の上限"])

    def test_missing_day_and_ai_worse_than_rule_raise_flags(self):
        good = series("11110", [1000] * 3 + [1300] * 7)
        bad = series("22220", [1000] * 3 + [700] * 7)
        by = {BENCHMARK_CODE: self.etf, "11110": good, "22220": bad}
        rec = DayRecord(day(0), [Candidate("11110", ["trend"]), Candidate("22220", ["trend"])],
                        [Verdict("11110", "trend", "not_recommend"), Verdict("22220", "trend", "recommend")])
        recs = [rec, DayRecord(day(2))]  # day(1) が抜けている
        acct = simulate_account(by, recs)
        rf = red_flags(by, recs, acct)
        self.assertEqual(rf.missing_days, [day(1)])
        self.assertIn("① 記録の抜け・誤り", rf.flags)
        self.assertIn("② AI推薦がAIなしのルールより5ポイント以上悪い", rf.flags)
        self.assertIn("赤信号", render(acct, rf))

    def test_no_ai_recommendation_means_gap_not_judged(self):
        a = series("11110", [1000] * 10)
        recs = [buy_record(0, "11110", 0, 0, 0, 0, rec=False)]
        acct = simulate_account({BENCHMARK_CODE: self.etf, "11110": a}, recs)
        rf = red_flags({BENCHMARK_CODE: self.etf, "11110": a}, recs, acct)
        self.assertIsNone(rf.ai_mean)
        self.assertIn("判定できない", render(acct, rf))


if __name__ == "__main__":
    unittest.main()
