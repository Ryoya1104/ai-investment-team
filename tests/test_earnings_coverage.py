import json
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import earnings_study
from earnings_coverage import compare, coverage, lock, run
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.synthetic import business_dates


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.days = business_dates("2026-01-05", 40)
        self.market = {c: [Bar(d, c, 990, 1000, 980, 990, 100000, 99000000,
                               990, 1000, 980, 990, 100000) for d in self.days]
                       for c in (BENCHMARK_CODE, "11110", "22220")}
        row = dict(code="1111", period_end="2025-12-31", release=self.days[10], months=9,
                   sales=120, prior_sales=100, op=5, prior_op=3, source="https://example.org/study",
                   view="keep", reason="fixture", section="page1")
        self.batch = dict(reviewer="fixture", reviewed=self.days[-1],
                          events=[row, dict(row, code="2222", view="avoid", months=12)])
        self.scope = dict(reviewed=self.days[-1], through=self.days[-1], periods=["2025-12-31"],
                          selection="fixture", selection_source="https://example.org/group",
                          issuers={"1111": dict(group="A", year_end_month=3),
                                   "2222": dict(group="B", year_end_month=12),
                                   "3333": dict(group="C", year_end_month=3)},
                          exclusions=[dict(code="3333", period_end="2025-12-31", release=self.days[12],
                                           category="adjusted_only", section="note1", reason="fixture",
                                           source="https://example.org/other")])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.locked = earnings_study.read(earnings_study.lock(self.base, self.batch))
        self.income = dict(fingerprint=self.locked["fingerprint"],
                           events=[dict(code=r["code"], source=r["source"], release=r["release"], parent_million=i)
                                   for i, r in enumerate(self.batch["events"])])

    def test_period_and_group_coverage(self):
        self.assertEqual(coverage(self.scope, self.batch)["1111"], "A")
        excluded = self.scope["exclusions"][0]
        for missing in ([], [excluded, excluded], [dict(excluded, code="1111")],
                        [dict(excluded, source="")], [dict(excluded, category="")],
                        [dict(excluded, release="2027-01-06")], [dict(excluded, reason="")]):
            with self.subTest(record=missing), self.assertRaises(ValueError):
                coverage(dict(self.scope, exclusions=missing), self.batch)
        with self.assertRaises(ValueError):
            coverage(dict(self.scope, periods=["2025-09-30", "2025-12-31"]), self.batch)
        with self.assertRaises(ValueError):
            coverage(dict(self.scope, selection_source="http://example.org"), self.batch)
        self.batch["events"][1]["months"] = 9
        with self.assertRaisesRegex(ValueError, "累計月数"):
            coverage(self.scope, self.batch)

    def test_same_slots_exclude_firm_and_separate_no_trades(self):
        before = deepcopy(self.locked)
        a = self.market["11110"]
        a[30] = replace(a[30], c=891, ac=891, l=890, al=890)
        result = compare(self.locked, self.scope, self.income, self.market)
        self.assertEqual(self.locked, before)
        self.assertEqual((result["expected"], result["excluded"]), (3, 1))
        overall = result["combined"]
        self.assertEqual(overall["positive"], 1)
        self.assertEqual(overall["withheld"][0]["code"], "1111")
        values = overall["returns"]["20"]
        self.assertAlmostEqual(values["delta"], .10095 / 2)
        self.assertAlmostEqual(values["positive"], -.001 / 2)
        self.assertAlmostEqual(values["excluded"]["1111"], 0)
        self.assertEqual((values["at_least"], values["combinations"]), (1, 2))
        self.assertEqual(result["by_group"]["C"]["excluded"], 1)
        self.assertEqual(result["by_group"]["C"]["returns"], {})
        self.assertIsNone(result["by_group"]["A"]["accounts"]["low_first"]["delta_yen"])
        self.assertFalse(overall["accounts"]["high_first"]["same_fills"])

    def test_unreviewed_income_or_date_changes_stop_calculation(self):
        with self.assertRaisesRegex(ValueError, "親会社帰属利益"):
            lock(self.base, self.scope, dict(self.income, events=[]))
        with self.assertRaisesRegex(ValueError, "末尾"):
            compare(self.locked, dict(self.scope, through=self.days[-2]), self.income, self.market)
        with self.assertRaisesRegex(ValueError, "価格"):
            compare(self.locked, dict(self.scope, through="2027-02-01"), self.income, self.market)

    def test_locked_material_and_reproducible_results(self):
        path = lock(self.base, self.scope, self.income)
        with patch("earnings_coverage.history", return_value=self.market):
            result = run(self.base, self.base)
            self.assertEqual(run(self.base, self.base), result)
        self.assertEqual(len(list((self.base / "coverage").glob("*.json"))), 1)
        edited = json.loads(path.read_text(encoding="utf-8"))
        edited["scope"]["issuers"]["1111"]["group"] = "B"
        path.write_text(json.dumps(edited), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "母集団"):
            run(self.base, self.base)
