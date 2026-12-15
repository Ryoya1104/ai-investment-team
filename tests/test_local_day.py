import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from swing.local_day import JST, inspect_day, prepare, save
from swing.synthetic import business_dates


class LocalDayTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("daily", "backfill", "meta"):
            (self.root / folder).mkdir()
        days = business_dates("2026-01-05", 85)
        self.day = days[-1]
        self.now = datetime.fromisoformat(self.day + "T16:00").replace(tzinfo=JST)
        codes = [str(i) for i in range(2000, 2100)]
        (self.root / "meta/codes.csv").write_text("code\n" + "\n".join(codes), encoding="utf-8")
        codes.append("1306")
        self.csv = self.root / "daily" / (self.day + ".csv")
        self.head = "date,code,open,high,low,close,volume,value,prev_close,source_date\n"
        self.rows = [f"{self.day},{c},1000,1010,990,1006,200000,200000000,1000,{self.day}\n" for c in codes]
        self.write(self.rows)
        (self.root / "backfill/2026-01-01.csv").write_text(
            "date,code,open,high,low,close,volume\n" +
            "".join(f"{d},{c},1000,1001,999,1000,100000\n" for d in days[:-1] for c in codes),
            encoding="utf-8")

    def write(self, rows):
        self.csv.write_text(self.head + "".join(rows), encoding="utf-8")

    def test_offline_pipeline_repeat_and_conflict(self):
        result = prepare(*inspect_day(self.root, self.now, 1))
        self.assertEqual(result["usable"], 101)
        self.assertTrue(result["tasks"])
        self.assertNotIn("13060", {t["code"] for t in result["tasks"]})
        path = save(self.root, result)
        self.assertEqual(path, save(self.root, result))
        with self.assertRaises(ValueError):
            save(self.root, dict(result, expected=102))

    def test_block_before_close_and_wrong_units(self):
        for now, scale in ((self.now.replace(hour=15, minute=29), 1), (self.now, 1000)):
            with self.assertRaises(ValueError):
                inspect_day(self.root, now, scale)

    def test_block_old_duplicate_bad_and_missing_etf(self):
        for rows in (self.rows[:-1], self.rows + self.rows[:1],
                     [self.rows[0].replace("," + self.day, ",2026-01-06")] + self.rows[1:],
                     [self.rows[0].replace("1010", "NaN")] + self.rows[1:]):
            self.write(rows)
            with self.assertRaises(ValueError):
                inspect_day(self.root, self.now, 1)
