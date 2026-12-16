import unittest

from light_results import percent, summarize
from tests.test_light_history import filing


def prior(**changes):
    return dict(filing(DiscNo="22", DiscDate="2025-02-03",
                       CurFYSt="2024-04-01", CurFYEn="2025-03-31",
                       CurPerSt="2024-04-01", CurPerEn="2024-12-31",
                       Sales="450", OP="12", NP="-8"), **changes)


class ResultsTest(unittest.TestCase):
    def test_same_period_yen_and_zero_missing_or_negative_denominators(self):
        data = summarize([filing(), prior()])
        self.assertEqual(data["comparison"], "matched")
        self.assertEqual(data["current"]["margin_pct"], "4.00")
        self.assertEqual(data["changes"]["OP"], {"delta": 8, "pct": "66.67"})
        self.assertEqual(data["changes"]["NP"], {"delta": 16, "pct": None})
        self.assertEqual(percent(-1, 32), "-3.13")
        self.assertEqual(percent(-1, 1000000), "0.00")
        data = summarize([filing(Sales="", OP="0", NP="-2"), prior(OP="0", NP="10")])
        self.assertIsNone(data["current"]["margin_pct"])
        self.assertEqual(data["changes"]["Sales"], {"delta": None, "pct": None})
        self.assertEqual(data["changes"]["NP"], {"delta": -12, "pct": "-120.00"})
        self.assertEqual(data["changes"]["OP"], {"delta": 0, "pct": None})

    def test_correction_by_publication_time_and_no_earlier_period_fallback(self):
        amended = filing(DiscTime="16:00:00", DiscNo="02", OP="")
        later_prior = prior(DiscDate="2026-02-03", DiscNo="99", Sales="400")
        forecasts = [filing(DocType=t, DiscDate="2026-02-05", DiscNo=str(i))
                     for i, t in enumerate(("DividendForecastRevision", "EarnForecastRevision"))]
        data = summarize([later_prior, prior(), amended, filing(), *forecasts])
        self.assertEqual(data["current"]["DiscNo"], "02")
        self.assertIsNone(data["current"]["OP"])
        self.assertEqual(data["previous"]["DiscNo"], "99")
        self.assertEqual(data["changes"]["Sales"]["pct"], "25.00")
        self.assertEqual(summarize(forecasts)["status"], "no_statement")
        empty = summarize([prior(), filing(OP="", Sales="", NP="")])
        self.assertEqual(empty["status"], "missing_amounts")
        self.assertEqual(empty["current"]["DiscNo"], "11")

    def test_ambiguity_invalid_period_values_and_multi_company(self):
        self.assertEqual(summarize([filing(), filing(DiscNo="9")])["status"], "ambiguous")
        with self.assertRaises(ValueError):
            summarize([filing(), prior(Code="10000")])
        for row in (filing(CurPerEn="2026-02-28"), filing(CurFYSt="2025-05-01"),
                    filing(CurPerType="FY"), filing(OP="NaN"), filing(OP="1.2"),
                    filing(Sales=True), filing(SigChgInC="not-a-flag")):
            with self.subTest(row=row):
                self.assertEqual(summarize([prior(), row])["status"], "invalid_statement")

    def test_changes_in_fiscal_period_or_basis_and_restatement(self):
        for previous, reason in (
                ([prior(CurPerSt="2024-05-01", CurFYSt="2024-05-01")], "no_period"),
                ([prior(CurFYEn="2025-02-28")], "no_period"),
                ([prior(DocType="3QFinancialStatements_NonConsolidated_JP")], "basis_changed"),
                ([prior(DocType="3QFinancialStatements_Consolidated_IFRS")], "basis_changed"),
                ([prior(), prior(DiscNo="30")], "ambiguous"), ([prior(OP="Inf")], "invalid_prior")):
            data = summarize([filing(), *previous])
            self.assertEqual(data["comparison"], reason)
            self.assertEqual(data["changes"], {})
        data = summarize([filing(RetroRst="true"), prior()])
        self.assertEqual(data["comparison"], "restated")
        self.assertIsNone(data["previous"])
        data = summarize([filing(SigChgInC="true"), prior()])
        self.assertEqual(data["current"]["flags"], ["SigChgInC"])

    def test_month_end_across_leap_years_both_directions(self):
        def feb(start, end):
            return filing(CurFYSt=start, CurPerSt=start, CurFYEn=end, CurPerEn=end, CurPerType="FY",
                          DiscNo=end, DocType="FYFinancialStatements_Consolidated_JP")
        a = feb("2022-03-01", "2023-02-28")
        b = feb("2023-03-01", "2024-02-29")
        c = feb("2024-03-01", "2025-02-28")
        for pair in ([a, b], [b, c]):
            self.assertEqual(summarize(pair)["comparison"], "matched")
