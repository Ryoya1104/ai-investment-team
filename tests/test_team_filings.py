import unittest
from datetime import datetime
from hashlib import sha256

from swing.forward import JST
from team_filings import compare, verify_source


HALF = """2026年３月期 第２四半期（中間期）決算短信〔日本基準〕（連結）
2025年11月8日
上 場 会 社 名 サンプル
コ ー ド 番 号 999A URL
（百万円未満切捨て）
1.2026年３月期第２四半期（中間期）の連結業績（2025年４月１日～2025年９月30日）
（1）連結経営成績（累計） （％表示は対前年中間期）
売上高 営業利益 経常利益 親会社株主に帰属する中間純利益
2026年３月期中間期 1,002 0.2 45 12.5 40 - 35 -
2025年３月期中間期 1,000 △3.5 40 - 35 - 35 -
2026年３月期中間期 32.14 -
"""
SCOPE = "当中間期における連結範囲の重要な変更 ： 有"


class FilingReviewTest(unittest.TestCase):
    def setUp(self):
        self.current = dict(CurFYEn="2026-03-31", CurPerSt="2025-04-01", CurPerEn="2025-09-30",
                            DiscDate="2025-11-08", DiscNo="20251107000001", CurPerType="2Q",
                            DocType="2QFinancialStatements_Consolidated_JP", Sales=1002000000,
                            OP=45000000, flags=["SigChgInC"])
        self.row = dict(code="999A0", current=self.current, comparison="matched",
                        previous=dict(Sales=1000000000, OP=40000000))

    def test_match_amounts_and_scope_without_recalculating(self):
        result = compare(HALF, SCOPE, self.row)
        self.assertEqual(result["previous"], [1000000000, 40000000])
        self.assertEqual(result["current"], [1002000000, 45000000])
        self.assertIs(result["scope_changed"], True)
        self.current["flags"] = []
        self.assertIs(compare(HALF.replace("切捨て", "四捨五入"), SCOPE.replace("有", "無"),
                              self.row)["scope_changed"], False)

    def test_nonconsolidated_no_period_is_not_zero(self):
        text = HALF.replace("（連結）", "（非連結）").replace("の連結業績", "の業績")
        text = text.replace("連結経営", "経営").replace("売上高", "営業収益")
        text = text.replace("中間期 ", "第3四半期 ").replace("第２四半期（中間期）", "第３四半期")
        text = text.replace("４月１日", "１月１日").replace("1,002 0.2 45 12.5", "－ － △10 －")
        text = text.replace("1,000 △3.5 40 - 35 - 35 -", "- - - - - - - -")
        self.current.update(CurPerSt="2025-01-01", CurPerType="3Q", Sales=None, OP=-10000000,
                            flags=[], DocType="3QFinancialStatements_NonConsolidated_JP")
        self.row.update(comparison="no_period", previous=None)
        result = compare(text, "", self.row)
        self.assertEqual(result["current"], [None, -10000000])
        self.assertEqual(result["previous"], [None, None])
        self.assertIsNone(result["scope_changed"])
        for line in ("0 - - - - - - -", "- - - - 8 - - -"):
            with self.assertRaises(ValueError):
                compare(text.replace("- - - - - - - -", line), "", self.row)

    def test_reject_wrong_company_period_basis_columns_or_ambiguous_totals(self):
        for old, new in (("999A", "999B"), ("11月8日", "11月9日"), ("９月30日", "９月29日"),
                         ("（連結）", "（非連結）"), ("百万円", "千円"), ("営業利益", "税前利益"),
                         ("1,002", "1,00"), ("1,002", "1,003"), ("1,000", "１"),
                         ("40 - 35", "△40 - 35"), ("日本基準", "IFRS")):
            with self.subTest(old=old), self.assertRaises(ValueError):
                compare(HALF.replace(old, new), SCOPE, self.row)
        with self.assertRaises(ValueError):
            compare(HALF + HALF, SCOPE, self.row)
        for text in ("", SCOPE + SCOPE, SCOPE.replace("有", "無")):
            with self.assertRaises(ValueError):
                compare(HALF, text, self.row)

    def test_pin_document_time_and_source(self):
        now = datetime(2025, 11, 10, tzinfo=JST)
        cutoff = "2025-11-08T16:00:00+09:00"
        raw = b"%PDF-1.7"
        meta = dict(url="https://www2.jpx.co.jp/disc/999A0/140120251107000001.pdf",
                    received="2025-11-09T01:00:00+09:00", sha256=sha256(raw).hexdigest())
        verify_source(meta, self.row, cutoff, now, raw)
        for patch in [dict(received=cutoff), dict(received="2025-11-11T00:00:00+09:00"),
                      dict(received="2025-11-09"), dict(sha256=""), dict(url=meta["url"] + "?x=1"),
                      dict(url=meta["url"].replace("999A0", "999B0")),
                      dict(url=meta["url"].replace("01.pdf", "02.pdf"))]:
            with self.assertRaises(ValueError):
                verify_source(dict(meta, **patch), self.row, cutoff, now, raw)
