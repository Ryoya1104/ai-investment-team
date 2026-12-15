import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from swing.bars import Bar
from swing.chart_units import restore
from swing.screen import common_exclusion, ScreenParams
from swing.synthetic import business_dates


class ChartUnitTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "events.csv"
        self.days = business_dates("2025-01-06", 90)
        self.market = {"11110": [Bar(d, "11110", 1000, 1020, 990, 1000, 100000,
                                    100000000, 1000, 1020, 990, 1000, 100000) for d in self.days]}

    def write(self, rows):
        self.path.write_text("code,ex_date,ratio\n" + rows, encoding="utf-8")

    def test_nominal_budget_but_adjusted_signal(self):
        self.write(f"1111,{self.days[80]},2\n1111,{self.days[85]},3\n")
        fixed = restore(self.market, self.path)["11110"]
        self.assertEqual([fixed[i].c for i in (79, 80, 84, 85)], [6000, 3000, 3000, 1000])
        self.assertAlmostEqual(fixed[79].ac, 1000)
        self.assertEqual(fixed[79].value, 600000000)
        self.assertEqual(fixed[79].volume, 100000)
        self.assertAlmostEqual(fixed[79].av, 600000)
        self.assertEqual(common_exclusion(fixed, 79, ScreenParams()), "100株で資金を超える")
        self.assertIsNone(common_exclusion(fixed, 85, ScreenParams()))
        self.assertEqual(self.market["11110"][79].c, 1000)
        with self.assertRaises(ValueError):
            restore({"11110": fixed}, self.path)

    def test_reject_incompatible_or_missing_events(self):
        line = f"1111,{self.days[80]},2\n"
        for rows in ("", line * 2, line.replace("1111,", "9999,"), "1111,2028-12-01,3",
                     "1111,2025-01-06,nan", "1111,2025-01-06,0"):
            self.write(rows)
            with self.assertRaises(ValueError):
                restore(self.market, self.path)
        self.write(line)
        self.market["11110"][0] = replace(self.market["11110"][0], value=1)
        with self.assertRaises(ValueError):
            restore(self.market, self.path)
