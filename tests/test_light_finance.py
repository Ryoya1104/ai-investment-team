import unittest

import light_finance as finance
from light_earnings_view import financials
from light_results import summarize
from tests.test_light_history import CODE, filing
from tests.test_light_results import prior


def annual(**changes):
    return dict(filing(DiscNo="9", DiscDate="2025-05-02", DocType="FYFinancialStatements_Consolidated_JP",
                       CurPerType="FY", CurPerSt="2024-04-01", CurPerEn="2025-03-31",
                       CurFYSt="2024-04-01", CurFYEn="2025-03-31",
                       NxtFYSt="2025-04-01", NxtFYEn="2026-03-31", NxFOP="55", ROE="0.125"),
                **changes)


def revision(**changes):
    return dict(filing(DiscNo="12", DiscDate="2026-03-06", DocType="EarnForecastRevision",
                       FOP="108", FNCOP="78"), **changes)


def info(rows):
    return finance.facts(rows, dict(summarize(rows), code=CODE))


class FinanceTest(unittest.TestCase):
    def test_reported_roe_and_ratio_keep_their_source(self):
        current = filing(EqAR="0.506", CFO="-100", ROE="0.800")
        short = annual(CurFYSt="2024-06-01", CurPerSt="2024-06-01")
        data = info([current, short, prior()])
        self.assertEqual(data["equity_ratio"]["value"], "50.60")
        self.assertEqual(data["cash_flow"]["value"], -100)
        self.assertEqual(data["roe"]["pct"], "12.50")
        self.assertEqual(data["roe"]["source"]["DiscNo"], "9")
        self.assertEqual(data["roe"]["days"], 304)
        self.assertIn("304日間", financials(data))
        self.assertEqual(info([current])["roe"]["status"], "no_annual")

    def test_only_actual_annual_roe_and_valid_strings(self):
        data = info([annual(ROE="", Eq="500"), filing(EqAR="NaN", CFO="1.5")])
        self.assertEqual(data["roe"]["status"], "missing")
        self.assertEqual(data["equity_ratio"]["status"], "invalid")
        self.assertEqual(data["cash_flow"]["status"], "invalid")
        self.assertEqual(finance.ratio("-0.21"), "-21.00")
        self.assertEqual(finance.ratio("0"), "0.00")
        mismatched = annual(DocType="FYFinancialStatements_NonConsolidated_JP")
        self.assertEqual(info([mismatched, filing()])["roe"]["status"], "basis_changed")

    def test_same_fiscal_year_across_next_and_current_forecast(self):
        fy = annual(FOP="900")
        latest = info([fy])["outlook"]
        self.assertEqual((latest["op"], latest["end"]), (55, "2026-03-31"))
        data = info([fy, filing(FOP="60")])["outlook"]
        self.assertEqual((data["op"], data["delta"]), (60, 5))
        self.assertEqual(data["previous"]["field"], "NxFOP")
        after = info([fy, filing(FOP="60"), revision()])["outlook"]
        self.assertEqual((after["op"], after["delta"]), (108, 48))
        self.assertEqual(after["previous"]["field"], "FOP")
        other = info([annual(NxtFYSt="2025-04-02"), filing(FOP="60")])
        self.assertNotIn("delta", other["outlook"])

    def test_standalone_statement_uses_fop_but_revision_uses_fncop(self):
        single = filing(DocType="3QFinancialStatements_NonConsolidated_JP", FOP="80")
        data = info([single, revision(), annual()])["outlook"]
        self.assertEqual((data["op"], data["delta"], data["field"]), (78, -2, "FNCOP"))
        missing = info([single, revision(FNCOP="")])["outlook"]
        self.assertEqual(missing["status"], "missing")

    def test_cannot_revive_missing_or_ambiguous_forecasts(self):
        current = filing(FOP="55")
        for row, status in ((revision(FOP=""), "missing"), (revision(CurFYSt=""), "unknown_year"),
                            (revision(CurFYSt="2025-05-01"), "different_year"),
                            (revision(DiscDate=current["DiscDate"]), "ambiguous"),
                            (revision(FOP="inf"), "invalid")):
            with self.subTest(row=row):
                self.assertEqual(info([current, row])["outlook"]["status"], status)
        data = info([current, revision(DocType="DividendForecastRevision"), annual()])
        self.assertEqual(data["outlook"]["op"], 55)
        self.assertIn("前回と同額", financials(data))
        data = info([annual(), filing(FOP=""), revision()])
        self.assertEqual(data["outlook"]["prior_status"], "missing")
        self.assertNotIn("delta", data["outlook"])

    def test_mixed_code_or_changed_statement_blocked(self):
        entry = dict(summarize([filing()]), code=CODE)
        with self.assertRaises(ValueError):
            finance.facts([filing(), annual(Code="11110")], entry)
        with self.assertRaises(ValueError):
            finance.facts([filing(DiscNo="1")], entry)
