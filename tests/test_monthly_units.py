"""分割後基準の調整済み出来高を当時の出来高と取り違えない。"""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
import hashlib

from monthly_units import inspect
from weekly_review import history


class MonthlyUnitsTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = Path(d.name)
        folder = root / "backfill"
        folder.mkdir()
        codes = ("11110", "13060")
        lines = [f"{day},{code},100,120,90,110,{qty}"
                 for day, qty in (("2025-01-30", 110), ("2025-01-31", 90), ("2025-02-03", 100),
                                  ("2025-03-03", 120), ("2025-03-04", 80)) for code in codes]
        (folder / "sample.csv").write_text("date,code,open,high,low,close,volume\n" + "\n".join(lines),
                                          encoding="utf-8")
        (root / "splits.csv").write_text("code,ex_date,ratio\n1111,2025-02-03,2\n", encoding="utf-8")
        self.market = history(root)
        self.path = root / "source"
        self.path.write_bytes(b"synthetic")
        self.ref = []
        for month in ("2025-01", "2025-03"):
            rows = []
            for code in codes:
                scale = 2 if code == "11110" and month == "2025-01" else 1
                rows.append(dict(code=code, days=2, volume=200, ohlc=[v * scale for v in (100, 120, 90, 110)]))
            doc = dict(source="https://example.org/fixture", sha256=hashlib.sha256(b"synthetic").hexdigest(),
                       rows=rows)
            self.ref.append(dict(month=month, documents=[doc]))

    def inspect(self):
        return inspect(self.market, self.ref, [self.path])

    def test_nominal_quotes_unadjusted_volume(self):
        result = self.inspect()
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["splits"], 1)
        self.assertEqual(result["checks"]["2025-01"], {"symbols": 2, "days": 2, "volume": 2, "ohlc": 2})
        self.assertEqual(self.market["11110"][0].av, 220)
        self.assertEqual(self.market["11110"][0].volume, 110)

    def test_separate_volume_dates_and_tiny_price_gap(self):
        stock, benchmark = self.ref[0]["documents"][0]["rows"]
        stock["volume"] = 400
        stock["days"] = 3
        benchmark["ohlc"][0] += 0.0002
        result = self.inspect()
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["differences"], [
            {"month": "2025-01", "code": "11110", "fields": ["days", "volume"]},
            {"month": "2025-01", "code": "13060", "fields": ["ohlc"], "max_price_gap": 0.0002}])

    def test_invalid_source_coverage_and_dates(self):
        source, = self.ref[0]["documents"]
        for docs in ([], [source] * 2, [dict(source, rows=source["rows"][:1])],
                     [dict(source, sha256="changed")], [dict(source, source="file:///private")]):
            self.ref[0]["documents"] = docs
            with self.assertRaises(ValueError):
                self.inspect()
        self.ref[0]["documents"] = [source]
        for month in ("2025-01", "2025-02", "2024-11", "2026-01"):
            self.ref[1]["month"] = month
            with self.assertRaises(ValueError):
                self.inspect()

    def test_reject_non_finite_or_fractional_and_wrong_files(self):
        rows = self.ref[0]["documents"][0]["rows"]
        before = rows[0]
        for changes in (dict(volume=True), dict(volume=1.2), dict(days=0),
                        dict(ohlc=[200, float("inf"), 180, 220]), dict(ohlc=[100, 90, 110, 110])):
            rows[0] = dict(before, **changes)
            with self.assertRaises(ValueError):
                self.inspect()
        rows[0] = before
        old = self.market["11110"][0]
        self.market["11110"][0] = replace(old, volume=3.1)
        with self.assertRaises(ValueError):
            self.inspect()
        self.market["11110"][0] = old
        self.path.write_bytes(b"replaced")
        with self.assertRaises(ValueError):
            self.inspect()
