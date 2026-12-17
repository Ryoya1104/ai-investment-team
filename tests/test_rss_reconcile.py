from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
import re
import unittest

from rss_reconcile import examples, reconcile, Position, Snapshot


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.now, self.empty, self.held, self.covered, self.closed = examples()
        self.buy, self.sell = self.covered.orders.rows
        self.fill, = self.held.fills.rows

    def rows(self, *values):
        return replace(self.empty, rows=values)

    def check(self, case, expected):
        self.assertEqual(reconcile(case, self.now), expected)

    def test_full_cycle(self):
        self.check(self.held, "保有・売り条件なし")
        self.check(self.covered, "保有・売り待機の数量整合")
        self.check(self.closed, "決済数量整合")
        self.check(replace(self.held, orders=self.empty), "注文の過不足")

    def test_empty_is_not_disconnected(self):
        blank = Snapshot(self.empty.key, 0, (), self.empty, self.empty, self.empty)
        self.check(blank, "照会範囲に記録なし")
        for field in ("orders", "fills", "holdings"):
            self.check(replace(blank, **{field: replace(self.empty, rows=None)}), "取得未完了")
            wrong = replace(getattr(self.held, field), key=("別口座", "0000"))
            self.check(replace(self.held, **{field: wrong}), "口座・銘柄不一致")

    def test_stale_or_inconsistent_sampling(self):
        for delta in (-31, -3, 1):
            fills = replace(self.held.fills, captured=self.now+timedelta(seconds=delta))
            self.check(replace(self.held, fills=fills), "時点不一致")
        stale = self.now-timedelta(seconds=31)
        views = {key: replace(getattr(self.held, key), captured=stale)
                 for key in ("orders", "fills", "holdings")}
        self.check(replace(self.held, **views), "時点不一致")

    def test_mismatches(self):
        self.check(replace(self.held, holdings=self.rows(Position(99, 0))), "保有数量不一致")
        self.check(replace(self.held, holdings=self.rows(Position(100, 101))), "保有記録不正")
        self.check(replace(self.held, fills=self.empty), "約定数量不一致")
        self.check(replace(self.held, fills=self.rows(replace(self.fill, quantity=True))), "約定記録不正")
        self.check(replace(self.held, fills=self.rows(replace(self.fill, price=Decimal("NaN")))), "約定記録不正")
        early = replace(self.fill, time=self.buy.received-timedelta(seconds=1))
        self.check(replace(self.held, fills=self.rows(early)), "約定時刻不一致")
        self.check(replace(self.held, opening=100), "保有枠外")

    def test_duplicate_and_ambiguous(self):
        self.check(replace(self.held, orders=self.rows(self.buy, self.buy)), "注文番号重複・不明")
        case = replace(self.held, expected_numbers=("B", "D"),
                       orders=self.rows(self.buy, replace(self.buy, number="D")))
        self.check(case, "約定の帰属不明")
        half = replace(self.fill, quantity=50)
        self.check(replace(self.held, fills=self.rows(half, half)), "同一約定の重複疑い")
        self.check(replace(self.held, fills=self.rows(half, replace(half, time=self.now))),
                   "保有・売り条件なし")

    def test_partial_fill_pending_cancel_and_failure(self):
        for state in ("出来有", "取消済（出来有）", "出来ず（出来有）"):
            partial = replace(self.held, orders=self.rows(replace(self.buy, state=state, filled=40)),
                              fills=self.rows(replace(self.fill, quantity=40)), holdings=self.rows(Position(40, 0)))
            self.check(partial, "一部約定・残数要照合")
        pending = replace(self.held, orders=self.rows(replace(self.buy, state="取消中（出来無）", filled=0)),
                          holdings=self.empty, fills=self.empty)
        self.check(pending, "取消確認待ち")
        for state, outcome in (("執行中", "買い手続き要照合"), ("取消済（出来無）", "買い未成立"),
                               ("不明", "注文状態不明"), ("約定", "注文状態・数量不一致")):
            self.check(replace(pending, orders=self.rows(replace(self.buy, state=state, filled=0))), outcome)

    def test_sell_coverage_and_expiry(self):
        def protective(**fields):
            return replace(self.covered, orders=self.rows(self.buy, replace(self.sell, **fields)))
        self.check(protective(stop_state=""), "保有・売り条件要照合")
        self.check(protective(until=self.now.date()-timedelta(days=1)), "保有・売り失効")
        self.check(protective(stop_state="取消済"), "保有・売り失効")
        self.check(protective(state="出来ず（出来無）"), "保有・売り失効")
        self.check(protective(quantity=50), "保有・売り条件要照合")
        self.check(replace(self.covered, holdings=self.held.holdings), "保有・売り条件要照合")
        part = replace(protective(filled=40, state="出来有"), holdings=self.rows(Position(60, 60)),
                       fills=self.rows(self.fill, replace(self.closed.fills.rows[1], quantity=40)))
        self.check(part, "一部約定・残数要照合")

    def test_prior_holding_sale(self):
        prior = replace(self.closed, opening=100, expected_numbers=("S",),
                        orders=self.rows(self.closed.orders.rows[1]), fills=self.rows(self.closed.fills.rows[1]))
        self.check(prior, "決済数量整合")


class ReadOnlyProbeTests(unittest.TestCase):
    def test_fixed_inquiry_formulas(self):
        script = (Path(__file__).resolve().parents[1]/"rss"/"ReadOnlyProbe.ps1").read_text(encoding="utf-8-sig")
        self.assertEqual(re.findall(r"=(Rss\w+)\(", script),
                         ["RssMarket", "RssOrderList", "RssExecutionList", "RssPositionList"])
        self.assertNotRegex(script.lower(), r"\.save|\.run\(|\.open\(|sendkeys|invoke-expression|\.evaluate\(")
        self.assertLess(script.index("if (-not $Lists"), script.index("=RssMarket"))
        self.assertLess(script.index("if ($report.quote -ne 'received'"), script.index("=RssOrderList"))
        self.assertIn("$book.Close($false)", script)
