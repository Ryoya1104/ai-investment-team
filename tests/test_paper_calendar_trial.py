from datetime import date, datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import paper_calendar_trial as trial
import paper_ir as ir
from tests.test_paper_daily import FIRST, previous, bars, TOMORROW, DAY

TODAY = date(2026, 12, 17)
CURRENT = dict(CurPerType="2Q", CurFYEn="2027-03-31", CurPerEn="2026-09-30", DiscDate="2026-11-10")
ROWS = [dict(PubDate=f"{y}-01-05", SchDate=f"{y}-02-12", FYE="0331", FQName="3Q")
        for y in (2025, 2026, 2027)]
PLAN = dict(status="observed", match="2026-10-10")
EMPTY = dict(status="次回日付なし", dates=[])


def assessment(plan=PLAN, current=CURRENT, rows=ROWS, sources=(EMPTY,), through="2026-12-24"):
    return trial.evaluate(TODAY.isoformat(), date.fromisoformat(through), plan, current, rows, sources, TODAY)


class Sources(unittest.TestCase):
    def test_issuer_only_explicit_announcement(self):
        page = """<title>ＪＣＲファーマ</title>
        <p>2027年1月11日</p><p>2027年3月期 第3四半期 決算説明会</p>
        <p>2027年1月</p><p>2027年3月期 第3四半期 決算発表</p>
        <p>2027年1月29日(金)</p><p>2027年3月期 第3四半期 決算発表</p>"""
        self.assertEqual(ir.issuer(page.encode(), "45520", TODAY)[1], [("2027-01-29", "2027-03", "3Q")])
        with self.assertRaises(ValueError):
            ir.issuer(page.encode(), "21380", TODAY)
        self.assertIn("変更", ir.issuer((page+"<p>決算発表延期</p>").encode(), "45520", TODAY)[0])

    def test_exchange_code_and_quarter(self):
        header = ["決算発表予定日", "コード", "", "", "決算期末", "", "", "種別"]
        row = [datetime(2027, 1, 29), "150A", "", "", datetime(2027, 3, 31), "", "", "第３四半期"]
        self.assertEqual(list(ir.exchange_rows([header, row], TODAY)),
                         [("150A0", ("2027-01-29", "2027-03", "3Q"))])
        fake = b'<a href="https://example.org/kessan03.xlsx">invalid</a>'
        self.assertEqual(ir.Page(fake).books, [])
        with self.assertRaises(ValueError):
            list(ir.exchange_rows([row], TODAY))

    def test_unknown_issuer_uses_exchange(self):
        def fetch(url):
            if url == ir.JPX:
                return b'<a href="./data/kessan10_1204.xlsx">list</a>'
            return b"book"
        with patch.object(ir, "workbook", return_value=[("99990", ("2027-01-25", "2027-03", "3Q"))]):
            result = ir.collect(["99990"], TODAY, fetch)
        self.assertEqual(assessment(sources=result["99990"])["kind"], "公表予定")
        self.assertFalse(assessment(sources=ir.collect(["99990"], TODAY, lambda _: b"")["99990"])["allowed"])


class CalendarRules(unittest.TestCase):
    def test_history_no_lookahead_and_boundary(self):
        result = assessment()
        self.assertEqual(result["kind"], "条件付き")
        self.assertEqual(result["forecast"]["samples"], 2)
        self.assertFalse(assessment(rows=ROWS[1:])["allowed"])
        self.assertFalse(assessment(through="2026-12-28")["allowed"])
        self.assertFalse(assessment(current=dict(CURRENT, DiscDate="2026-12-18"))["allowed"])
        self.assertFalse(assessment(plan=dict(PLAN, match=None))["allowed"])
        self.assertFalse(assessment(current=dict(CURRENT, CurFYEn="2027-05-31"))["allowed"])

    def test_postponed_conflicting_wrong_quarter(self):
        official = dict(status="日付掲載", dates=[["2027-01-29", "2027-03", "3Q"]])
        self.assertTrue(assessment(sources=[official])["allowed"])
        for other in (dict(status="変更・未定の記載あり", dates=[]),
                      dict(status="日付掲載", dates=[["2027-02-01", "2027-03", "3Q"]])):
            self.assertFalse(assessment(sources=[official, other])["allowed"])
        self.assertFalse(assessment(sources=[dict(official, dates=[["2027-01-29","2027-03","FY"]])])["allowed"])
        for plan in (dict(PLAN, undecided=[{}]), dict(status="pending"),
                     dict(PLAN, upcoming=[dict(SchDate="2026-12-20")])):
            self.assertFalse(assessment(plan=plan, sources=[official])["allowed"])

    def test_two_arms_and_no_duplicate(self):
        order = previous()["order"]
        plan = dict(date=DAY, original="original", version=1, recorded=DAY+"T21:12:00+09:00",
                    trading=[TOMORROW], items=[dict(code="33330", order=order, strict=False)])
        def outcome(series):
            return trial.outcomes(plan, {"33330": series}, TOMORROW)["33330"]
        self.assertTrue(outcome([])["held"])
        self.assertAlmostEqual(outcome(bars([FIRST, (101,105,89,93)]))["pnl"], -1009.5)
        self.assertFalse(outcome(bars([FIRST, (110,115,105,109)]))["bought"])
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            trial.save(home/trial.FOLDER/"plans", plan)
            row = dict(date=DAY, next=TOMORROW, source="test", checksum="original", recorded=DAY+"T21:00:00+09:00")
            with patch.object(trial, "register") as register:
                trial.update(None, home, [row], None, None)
                register.assert_not_called()
            with self.assertRaises(ValueError):
                trial.load(home, dict(row, checksum="modified"))
            with self.assertRaises(ValueError):
                trial.save(home/trial.FOLDER/"plans", dict(plan, items=[]))
