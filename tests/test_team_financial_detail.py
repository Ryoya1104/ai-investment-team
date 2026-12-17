from copy import deepcopy
from datetime import datetime
import unittest

import light_packet
import team_financial_detail as detail
from tests.test_light_finance import annual, revision
from tests.test_light_history import CODE, filing
from tests.test_light_results import prior


DAY = "2026-03-06"
AT = datetime.fromisoformat(DAY+"T18:15:00+09:00")


def inputs(rows, daily="observed"):
    summary = detail.results.summarize(rows)
    entry = dict(summary, received=DAY+"T17:03:00+09:00", code=CODE)
    facts = detail.finance.facts(rows, entry) if summary["status"] == "linked" else None
    material = light_packet.fundamental(entry, facts, daily)
    return [DAY, AT, daily, entry, rows, material, CODE]


def check(rows, daily="observed"):
    return detail.inspect(*inputs(rows, daily))


class AmountTests(unittest.TestCase):
    def test_actual_turnaround_missing_and_zero(self):
        args = inputs([dict(prior(), OP="-4000000"), filing(OP="5000000", SigChgInC="true")])
        self.assertEqual(args[-2]["reason"], "growth_unavailable")
        before = deepcopy(args)
        info = detail.inspect(*args)
        self.assertEqual(args, before)
        self.assertTrue(info["actual"]["partial"])
        self.assertIn("営業赤字から黒字へ転換", detail.render(info))
        self.assertIn("-4,000,000円 → 5,000,000円", detail.render(info))
        brief = detail.phrases(info)
        self.assertEqual(brief["前年同期と金額比較"], ["売上高は前年同期比で増加", "営業赤字から黒字へ転換"])
        self.assertIn("連結範囲の重要な変更", brief["当期の注記"])
        for value in ("2026", CODE, "4000000", "5000000", "DiscNo", "円"):
            self.assertNotIn(value, repr(brief))
        reverse = check([prior(), filing(OP="-9")])
        self.assertIn("黒字から赤字", detail.render(reverse))
        blank = check([dict(prior(), OP=""), filing(OP="0")])
        self.assertIn("前年同期の営業損益の金額が未確認", detail.render(blank))
        self.assertNotIn("ゼロ", detail.render(blank))
        zero = check([dict(prior(), OP="-3"), filing(OP="0")])
        self.assertIn("損益ゼロ", detail.render(zero))

    def test_forecast_separates_operating_and_bottom_line(self):
        now = annual(NxFOP="-45", NxFNp="-79")
        change = revision(FOP="-45", FNP="-26")
        check_data = check([now, change])
        current = check_data["revision"]
        self.assertNotIn("actual", check_data)
        self.assertEqual(current["end"], now["NxtFYEn"])
        self.assertEqual(detail.phrases(check_data)["同じ年度の会社予想"],
                         ["通期の営業損益予想は前回と同額（赤字予想）", "通期の最終損益予想は上方修正（赤字予想）"])
        self.assertIn("-79円 → -26円", detail.render(check_data))
        for val in ("", None, "invalid"):
            absent = check([now, dict(change, FNP=val)])
            self.assertNotIn("NP", absent["revision"]["pairs"])
            self.assertIn("最終損益予想は比較保留", detail.render(absent))
        non = annual(NxFNp="54", DocType="FYFinancialStatements_NonConsolidated_JP")
        single = check([non, revision(FNP="40", FNCNP="77")])
        self.assertEqual(single["revision"]["pairs"]["NP"]["current"], 77)
        self.assertNotIn("NP", check([non, revision(FNP="40")])["revision"]["pairs"])

    def test_previous_unavailable_or_ambiguous_is_not_replaced(self):
        now = annual(NxFNp="18")
        last = revision(FNP="40")
        for raw in ([now], [now, dict(last, CurFYSt="2025-05-01")],
                    [now, dict(last, CurFYEn="2026-04-30")],
                    [now, dict(last, DiscNo="13"), last],
                    [now, filing(FOP="", FNP="39"), last],
                    [now, filing(FOP="50", DocType="3QFinancialStatements_NonConsolidated_JP"), dict(last, FNCOP="")]):
            self.assertNotIn("revision", check(raw))
        separate = check([now, filing(FOP="50", DocType="3QFinancialStatements_NonConsolidated_JP"), last])
        self.assertEqual(separate["revision"]["pairs"]["OP"]["current"], 78)
        data = check([now, filing(FOP="80", FNP=""), last])
        self.assertNotIn("NP", data["revision"]["pairs"])
        self.assertEqual(data["revision"]["pairs"]["OP"]["prior"], 80)
        self.assertEqual(check([now, last], daily="pending"), {})
        self.assertIn("basis", check([dict(prior(), DocType="3QFinancialStatements_NonConsolidated_JP"), filing()]))

    def test_identity_period_receipt_timing(self):
        base = inputs([prior(), filing()])
        for change in (lambda a: a[-2].update(status="held"), lambda a: a[-3][0].update(Code="11110"),
                       lambda a: a[-3][0].update(Sales="100"), lambda a: a[-4].update(code="21110"),
                       lambda a: a[-4].update(received=DAY+"T18:24:00+09:00"),
                       lambda a: a[-4].update(received="2026-02-02T10:00:00+09:00")):
            args = deepcopy(base)
            change(args)
            with self.assertRaises(ValueError):
                detail.inspect(*args)


    def test_other_period_amounts_do_not_replace_the_earlier_actual(self):
        adjacent = prior(DiscNo="31", DiscDate="2024-11-05", CurPerEn="2024-09-30", CurPerType="2Q",
                         DocType="2QFinancialStatements_Consolidated_JP", OP="4")
        change = dict(adjacent, DiscNo="32", DiscDate="2025-05-01", OP="-23")
        rows = [prior(), filing(), adjacent]
        data = check([*rows, change])
        self.assertEqual(data["actual"]["check"], [dict(end="2024-09-30", field="OP")])
        self.assertEqual(data["actual"]["pairs"]["OP"]["prior"], 12)
        self.assertIn("原文の確認", detail.phrases(data)["比較の注意"])
        self.assertNotIn("2024", repr(detail.phrases(data)))
        self.assertIn("2025-02-03 → 2026-02-02", detail.render(data))
        self.assertIn("2024-09-30", detail.render(data))
        self.assertNotIn("-23円", detail.render(data))
        for diff in (dict(OP="4"), dict(OP=""), dict(OP="1.8"), dict(DiscDate="2024-11-11"),
                     dict(CurFYEn="2025-04-30"), dict(DocType="2QFinancialStatements_Consolidated_IFRS")):
            without = check([*rows, dict(change, **diff)])
            self.assertNotIn("比較の注意", detail.phrases(without))

    def test_forecasts_across_statements_despite_unavailable_actual_growth(self):
        first = annual(NxFOP="85", NxFNp="47")
        latest = filing(FOP="98", FNP="47")
        info = check([prior(OP="-20"), first, latest])
        self.assertTrue(info["actual"]["partial"])
        self.assertIn("赤字から黒字へ転換", detail.render(info))
        self.assertIn("2025-05-02 決算短信 → 2026-02-02 決算短信", detail.render(info))
        self.assertEqual(detail.phrases(info)["同じ年度の会社予想"],
                         ["通期の営業損益予想は上方修正（黒字予想）", "通期の最終損益予想は前回と同額（黒字予想）"])
        self.assertEqual(info["revision"]["pairs"]["OP"]["prior"], 85)
        outlook = detail.finance.facts([first, latest], inputs([first, latest])[3])["outlook"]
        with self.assertRaises(ValueError):
            detail.revision([first, latest], dict(outlook, delta=0))

    def test_latest_pair_from_the_same_year_and_basis_only(self):
        annual_row = annual(NxFOP="55", NxFNp="10")
        middle = filing(DiscNo="8", CurPerType="2Q", CurPerEn="2025-09-30", DiscDate="2025-11-12",
                        DocType="2QFinancialStatements_Consolidated_JP", FOP="30", FNP="40")
        late = filing(FOP="30", FNP="0")
        report = check([annual_row, middle, late])
        self.assertEqual(detail.phrases(report)["同じ年度の会社予想"],
                         ["通期の営業損益予想は前回と同額（黒字予想）", "通期の最終損益予想は下方修正（損益ゼロ予想）"])
        self.assertEqual(report["revision"]["pairs"]["NP"]["prior"], 40)
        for change in (dict(FOP=""), dict(DocType="2QFinancialStatements_Consolidated_IFRS")):
            self.assertNotIn("revision", check([annual_row, dict(middle, **change), late]))
        self.assertNotIn("NP", check([annual_row, dict(middle, FNP=""), late])["revision"]["pairs"])
        self.assertNotIn("revision", check([annual(NxtFYEn="2026-04-30"), late]))
        ambiguous = dict(middle, DiscNo="93")
        self.assertNotIn("revision", check([annual_row, middle, ambiguous, late]))
        another = revision(DiscDate="2025-12-01", FOP="59", FNP="40")
        update = check([annual_row, middle, another, late])["revision"]
        self.assertEqual(update["formats"], ["業績予想修正", "決算短信"])
        self.assertEqual(update["pairs"]["OP"]["prior"], 59)
        self.assertEqual(update["pairs"]["OP"]["current"], 30)
