"""RSSのCSV読み込みのテスト（架空のデータ、オフライン）。"""

import tempfile
import unittest
from pathlib import Path

from swing.rss import load_store, to5, write_refetch_request
from swing.synthetic import business_dates

HEAD = "date,code,open,high,low,close,volume,value,prev_close\n"


def write_daily(root, day, rows):
    p = Path(root) / "daily"
    p.mkdir(parents=True, exist_ok=True)
    (p / f"{day}.csv").write_text("﻿" + HEAD + "".join(rows), encoding="utf-8")


def market(day, closes, prev=None, n=120):
    """n社ぶんの1日。closes[i] が i番目の銘柄の終値。"""
    rows = []
    for i in range(n):
        k = int(day[-2:])  # 日ごとに値を変える（同じ値が続くと休場日とみなされるため）
        c = closes[i] if i < len(closes) else 1000 + i + k
        pc = "" if prev is None else (prev[i] if i < len(prev) else 1000 + i + k - 1)
        rows.append(f"{day},{1300 + i},{c},{c},{c},{c},1000,{c * 1000},{pc}\n")
    return rows


class TestRss(unittest.TestCase):
    def test_code_to_5digits(self):
        self.assertEqual((to5("7203"), to5("130A"), to5("7203.T"), to5("72030")),
                         ("72030", "130A0", "72030", "72030"))

    def test_daily_and_split_factor(self):
        d = business_dates("2025-01-06", 3)
        with tempfile.TemporaryDirectory() as root:
            write_daily(root, d[0], market(d[0], [2000]))
            write_daily(root, d[1], market(d[1], [2000], prev=[2000]))
            # 3日目に1→2の分割。RSSの前日終値は分割後の基準で1000と出る想定
            write_daily(root, d[2], market(d[2], [1000], prev=[1000]))
            by_code, rep = load_store(root)
            s = by_code["13000"]
            self.assertEqual(rep.days, d)
            self.assertEqual([b.ac for b in s], [1000, 1000, 1000])
            self.assertEqual([b.c for b in s], [2000, 2000, 1000])
            self.assertEqual(rep.refetch, ["13000"])
            self.assertEqual(rep.errors, [])

    def test_stale_and_thin_days_are_rejected(self):
        d = business_dates("2025-01-06", 3)
        with tempfile.TemporaryDirectory() as root:
            write_daily(root, d[0], market(d[0], [2000]))
            same = [r.replace(d[0], d[1]) for r in market(d[0], [2000])]
            write_daily(root, d[1], same)  # 前の日と全く同じ値（休場日など）
            write_daily(root, d[2], market(d[2], [2100], n=5))  # 5社しか取れなかった
            _, rep = load_store(root)
            self.assertEqual(rep.days, [d[0]])
            self.assertEqual(len(rep.errors), 2)

    def test_date_mismatch_is_error(self):
        with tempfile.TemporaryDirectory() as root:
            write_daily(root, "2025-01-07", market("2025-01-06", [2000]))
            _, rep = load_store(root)
            self.assertEqual(rep.days, [])
            self.assertIn("ファイル名と違う", rep.errors[0])

    def test_backfill_wins_over_daily_and_missing_values_skip(self):
        d = business_dates("2025-01-06", 2)
        with tempfile.TemporaryDirectory() as root:
            write_daily(root, d[0], market(d[0], [2000]) + [f"{d[0]},9999,,,,,0,,\n"])
            bf = Path(root) / "backfill"
            bf.mkdir()
            (bf / f"{d[1]}.csv").write_text(
                "date,code,open,high,low,close,volume\n"
                f"{d[0]},1300,1000,1000,1000,1000,2000\n{d[1]},1300,1010,1010,1010,1010,2000\n", encoding="utf-8")
            by_code, rep = load_store(root)
            self.assertEqual([b.c for b in by_code["13000"]], [1000, 1010])
            self.assertNotIn("99990", by_code)
            self.assertEqual(by_code["13000"][0].value, 1000 * 2000)

    def test_value_scale_and_refetch_file(self):
        with tempfile.TemporaryDirectory() as root:
            write_daily(root, "2025-01-06", market("2025-01-06", [2000]))
            by_code, _ = load_store(root, value_scale=1000)
            self.assertEqual(by_code["13000"][0].value, 2000 * 1000 * 1000)
            p = write_refetch_request(root, ["72030", "130A0"])
            self.assertEqual(p.read_text(encoding="utf-8"), "7203\n130A\n")

    def test_missing_day_is_not_a_split(self):
        # 2日目のファイルがない（PCを動かさなかった）。3日目の前日終値は手元の1日目の終値と違うが、分割ではない
        d = business_dates("2025-01-06", 3)
        with tempfile.TemporaryDirectory() as root:
            write_daily(root, d[0], market(d[0], [2000]))
            write_daily(root, d[2], market(d[2], [2100], prev=[2050]))
            by_code, rep = load_store(root)
            self.assertEqual([b.ac for b in by_code["13000"]], [2000, 2100])
            self.assertEqual(rep.refetch, [])

    def test_first_daily_after_backfill_checked_for_split_and_stale(self):
        d = business_dates("2025-01-06", 3)
        with tempfile.TemporaryDirectory() as root:
            bf = Path(root) / "backfill"
            bf.mkdir()
            k = int(d[0][-2:])  # market() の前日終値の決め方に合わせる
            rows = "".join(f"{d[0]},{1300 + i},{c},{c},{c},{c},1000\n"
                           for i, c in ((i, 1000 + i + k) for i in range(120)))
            (bf / f"{d[0]}_1600_p0001.csv").write_text("date,code,open,high,low,close,volume\n" + rows, encoding="utf-8")
            # 1日目の翌日に1→2の分割（1300だけ）。前日終値が500と出る
            write_daily(root, d[1], market(d[1], [520], prev=[500]))
            by_code, rep = load_store(root)
            self.assertEqual([b.ac for b in by_code["13000"]], [500, 520])
            self.assertEqual(rep.refetch, ["13000"])
            # 休場日に取った（まとめ取りの最後の足と同じ値）なら使わない
            (Path(root) / "daily" / f"{d[1]}.csv").unlink()
            same = [f"{d[1]},{1300 + i},{c},{c},{c},{c},1000,0,\n" for i, c in ((i, 1000 + i + k) for i in range(120))]
            write_daily(root, d[1], same)
            _, rep = load_store(root)
            self.assertEqual(rep.days, [])


if __name__ == "__main__":
    unittest.main()
