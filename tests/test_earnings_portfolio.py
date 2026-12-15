import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

from earnings_audit import orders
from earnings_portfolio import collect, simulate, variants
from swing.backtest import BENCHMARK_CODE
from swing.forward import digest, fingerprints
from swing.paper import DayRecord
from tests.test_candidate_order import fixture


class EarningsPortfolioTests(unittest.TestCase):
    def setUp(self):
        self.market, _, _ = fixture()
        etf = self.market[BENCHMARK_CODE]
        self.days = [b.date for b in etf[-4:]]
        self.first = self.days[0]
        etf[-4] = replace(etf[-4], ac=2010, c=2010)
        self.a = dict(code="1111", release=self.first, numeric=True, kept=True)
        self.b = dict(self.a, code="2222")
        self.later = dict(self.a, code="3333", release=self.days[2])
        self.empty = [DayRecord(d) for d in self.days]
        self.args = self.market, self.days

    def test_priority_overlap_and_mismatched_slips(self):
        base, _ = orders(self.market, [self.b], self.days, False)
        before = deepcopy(base)
        rows, extra, info = variants(*self.args, base, {"positive": [self.a, self.b]})["positive"]
        self.assertEqual(info, dict(selected=2, sizing=0, blocked=0, overlap=1, added=1))
        self.assertEqual(extra, {(self.first, "11110")})
        self.assertEqual([p.code for p in rows[0].picks], ["22220", "11110"])
        self.assertEqual(base, before)
        base[0].picks[0] = replace(base[0].picks[0], shares=900)
        with self.assertRaisesRegex(ValueError, "注文条件"):
            variants(*self.args, base, {"positive": [self.b]})

    def test_gate_applies_to_new_candidates_and_exclusion_preserves_original(self):
        # 決算後の値幅を小さくし、先に買った株が後日の余力を使い続ける状況を作る。
        bars = self.market["11110"]
        bars[-3:] = [replace(b, h=1001, l=999, ah=1001, al=999) for b in bars[-3:]]
        base, _ = orders(self.market, [self.later], self.days, False)
        result = simulate(*self.args, base, {"positive": [self.a, self.later]}, 3)
        arm = result["accounts"]["positive"]
        self.assertEqual(arm["selection"]["blocked"], 1)
        self.assertEqual(arm["outcomes"][0]["counts"], {"filled": 3})
        self.assertEqual(arm["fill_changes"], dict(added=1, lost=1, gained=0))
        self.assertEqual(result["without_issuer"]["11110"]["comparison"]["status"], "no_change")
        self.assertEqual(result["accounts"]["positive_ungated"]["selection"]["overlap"], 1)
        self.assertEqual(result["held"], ["11110", "33330"])
        with self.assertRaisesRegex(ValueError, "11110"):
            simulate(*self.args, base, {"positive": [self.a]}, 1, {"33330": {}})

    def test_no_fills_or_already_committed_capacity(self):
        base, _ = orders(self.market, [self.b], self.days, False)
        result = simulate(*self.args, base, {"positive": [self.a]}, 2)
        arm = result["accounts"]["positive"]
        self.assertEqual(arm["outcomes"][0]["counts"], {"1日に新しく買う数の上限": 2})
        self.assertEqual(arm["comparison"]["tied"], 2)
        other = simulate(*self.args, self.empty, {"positive": []}, 3)
        self.assertFalse(other["without_issuer"])
        self.assertIsNone(other["accounts"]["base"]["profit"])
        self.assertEqual(other["accounts"]["positive"]["comparison"]["status"], "no_fills")
        with self.assertRaises(ValueError):
            simulate(*self.args, base, {"positive": []}, 0)

    def test_all_batches_share_history_and_unique_dates_and_periods(self):
        stamp = digest(fingerprints(self.market, self.days[-1]))

        def source(row):
            raw = dict(row, period_end="2025-09-30")
            key = row["code"], row["release"]
            return (dict(fingerprint=row["code"], batch=dict(events=[raw])),
                    dict(rows=[row], bps=5), self.market, {key: 3}, {key: "flat"}, {})

        with patch("earnings_portfolio.verified_inputs", side_effect=lambda r, root: source(r)):
            arms, docs, n = collect([self.b, self.a], "root", self.days, stamp)
            self.assertEqual((len(arms["positive"]), n), (2, 2))
            self.assertEqual(docs[0]["inputs"], self.a["code"])
            for other in (self.a, dict(self.a, release=self.days[1])):
                with self.assertRaisesRegex(ValueError, "重複"):
                    collect([self.a, other], "root", self.days, stamp)
            with self.assertRaisesRegex(ValueError, "価格"):
                collect([self.b], "root", self.days, "different")
            with self.assertRaisesRegex(ValueError, "公表日"):
                collect([self.b], "root", self.days[1:], stamp)
            with self.assertRaises(ValueError):
                collect([], "root", self.days, stamp)
