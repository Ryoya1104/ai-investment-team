import csv
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from forward_intake import intake
from swing.forward import JST, run
from swing.rss import BACKFILL_COLUMNS
from swing.synthetic import make_market


class IntakeTest(unittest.TestCase):
    seed = 9

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.series = make_market(n_codes=2, n_days=145, seed=self.seed)
        self.base = {k: v[:85] for k, v in self.series.items()}
        self.days = [b.date for b in next(iter(self.series.values()))]
        self.start, self.end = self.at(84), self.at(144)
        day = self.start
        self.cal = []
        while day < self.end:
            day += timedelta(days=1)
            d = day.date().isoformat()
            self.cal.append(dict(Date=d, HolDiv=int(d in self.days)))
        (self.root / "backfill").mkdir()
        self.chart = self.root / "chart.csv"
        self.write(self.root / "backfill" / "test.csv", self.rows(0, 84))
        run("freeze", self.root, self.base, self.start)

    def at(self, n):
        return datetime.fromisoformat(self.days[n] + "T16:00").replace(tzinfo=JST)

    def rows(self, start, end):
        return [[b.date, c, b.o, b.h, b.l, b.c, b.volume]
                for c, series in self.series.items() for b in series[start:end + 1]]

    def write(self, path, rows):
        with path.open("w", newline="", encoding="utf-8") as out:
            csv.writer(out).writerows([BACKFILL_COLUMNS, *rows])

    def capture(self, n, rows):
        self.write(self.chart, rows)
        return intake(self.root, self.cal, self.at(n), self.chart)

    def test_due_and_earliest_date(self):
        self.assertEqual(intake(self.root, self.cal, self.start)["saved"], 0)
        self.assertEqual(intake(self.root, self.cal, self.at(85).replace(hour=15))["expected"], 0)
        self.assertEqual(intake(self.root, self.cal, self.at(86))["missing"], self.days[85:87])
        self.write(self.chart, self.rows(84, 86))
        with self.assertRaises(ValueError):
            intake(self.root, self.cal, self.at(86).replace(hour=14), self.chart)
        friday = next(n for n in range(85, 100) if self.at(n).weekday() == 4)
        self.assertEqual(intake(self.root, self.cal, self.at(friday) + timedelta(days=2))["expected"],
                         friday - 84)

    def test_invalid_batch_never_saves(self):
        rows = self.rows(84, 86)
        for bad in (rows[1:], rows[:-1], rows + rows[:1], self.rows(84, 87),
                    rows[:-1] + [[*rows[-1][0:2], 1, 1, 2, 1, 1]],
                    rows[:-1] + [[*rows[-1][:-1], "inf"]],
                    rows[:-1] + [[rows[-1][0], "9999", *rows[-1][2:]]],
                    [[*rows[0][:-1], 1]] + rows[1:]):
            with self.assertRaises(ValueError):
                self.capture(86, bad)
        self.assertFalse((self.root / "sessions").exists())

    def test_resume_preserves_records(self):
        first = self.capture(86, self.rows(84, 86))
        self.assertFalse(first["scored"])
        folder = self.root / "sessions"
        day = folder / (self.days[85] + ".json")
        day.unlink()
        rows = self.rows(84, 87)
        rows[2][-1] = 100
        with self.assertRaises(ValueError):
            self.capture(87, rows)
        self.assertFalse(day.exists())
        self.assertEqual(self.capture(87, self.rows(84, 87))["saved"], 3)
        saved = json.loads(day.read_text(encoding="utf-8"))
        next(iter(saved["bars"].values()))[-1] = 9
        day.write_text(json.dumps(saved), encoding="utf-8")
        with self.assertRaises(ValueError):
            intake(self.root, self.cal, self.at(87))

    @patch("swing.forward.compare", return_value={"test": True})
    def test_only_scores_complete_window(self, compare):
        self.capture(143, self.rows(84, 143))
        compare.assert_not_called()
        self.assertTrue(self.capture(144, self.rows(84, 144))["scored"])
        self.assertTrue(intake(self.root, self.cal, self.end)["scored"])
        self.assertEqual(len(list((self.root / "scores").glob("*.json"))), 1)
        self.assertEqual(compare.call_args.args[0], self.series)
        run("check", self.root, self.base, self.end)
