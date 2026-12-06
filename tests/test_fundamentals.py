import unittest

from swing.fundamentals import fundamental_materials


def row(disc, per, end, sales, op, **kw):
    r = {"DiscDate": disc, "DiscTime": "15:00:00", "DocType": "FYFinancialStatements_Consolidated_JP" if per == "FY"
         else f"{per}FinancialStatements_Consolidated_JP", "CurPerType": per, "CurPerEn": end, "Sales": sales, "OP": op}
    r.update(kw)
    return r


ROWS = [
    row("2025-05-10", "FY", "2025-03-31", "1000", "100", EPS="50", BPS="500", NP="60", Eq="600", EqAR="0.5", CFO="80"),
    row("2025-11-10", "2Q", "2025-09-30", "520", "50", EqAR="0.52"),
    row("2026-05-10", "FY", "2026-03-31", "1200", "130", EPS="60", BPS="550", NP="70", Eq="700", EqAR="0.55", CFO="90"),
    row("2026-11-10", "2Q", "2026-09-30", "650", "40", EqAR="0.56"),
    {"DiscDate": "2026-08-01", "DocType": "EarnForecastRevision", "CurPerType": "FY", "CurPerEn": "2027-03-31", "Sales": "", "OP": ""},
]


class FundamentalTest(unittest.TestCase):
    def values(self, as_of, close=1200.0):
        m = fundamental_materials(ROWS, close, as_of)
        return None if m is None else {x.field: x.value for x in m}

    def test_uses_only_disclosed_and_same_period_last_year(self):
        v = self.values("2026-09-30")
        self.assertEqual(v["sales_growth_pct"], "20.00")
        self.assertEqual(v["op_growth_pct"], "30.00")
        self.assertEqual(v["period_type"], "通期")
        self.assertEqual(v["per_actual"], "20.00")
        self.assertEqual(v["pbr"], "2.18")
        self.assertEqual(v["roe_pct"], "10.00")
        self.assertEqual(v["cfo_yen"], "90")

    def test_quarter_compares_with_last_years_quarter(self):
        v = self.values("2026-11-30")
        self.assertEqual(v["period_type"], "第2四半期累計")
        self.assertEqual(v["sales_growth_pct"], "25.00")
        self.assertEqual(v["op_growth_pct"], "-20.00")
        self.assertIn("四半期", v["cfo_yen"])

    def test_no_prior_year_means_none(self):
        self.assertIsNone(self.values("2025-12-01"))
        self.assertIsNone(self.values("2025-01-01"))


if __name__ == "__main__":
    unittest.main()
