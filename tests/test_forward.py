import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from swing.backtest import BENCHMARK_CODE
from swing.forward import JST, calendar_window, run
from swing.synthetic import make_market


class ForwardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = make_market(n_codes=3, n_days=150, seed=3)
        self.base = {k: v[:85] for k, v in self.data.items()}
        self.days = [b.date for b in self.data[BENCHMARK_CODE]]
        self.start = datetime.fromisoformat(self.days[84] + "T16:00").replace(tzinfo=JST)
        self.end = datetime.fromisoformat(self.days[144] + "T16:00").replace(tzinfo=JST)
        self.cal = []
        day = self.start
        while day < self.end:
            day += timedelta(days=1)
            d = day.date().isoformat()
            self.cal.append({"Date": d, "HolDiv": int(d in self.days)})

    def test_freeze_and_changed_inputs(self):
        for bad in (self.start.replace(hour=13), self.start + timedelta(days=1)):
            with self.assertRaises(ValueError):
                run("freeze", self.root, self.base, bad)
        path = run("freeze", self.root, self.base, self.start)
        self.assertEqual(path, run("check", self.root, self.data, self.end))
        with self.assertRaises(ValueError):
            run("freeze", self.root, self.base, self.start)
        with patch("swing.forward.PATHS", 5), self.assertRaises(ValueError):
            run("check", self.root, self.data, self.end)
        self.data[BENCHMARK_CODE][1] = replace(self.data[BENCHMARK_CODE][1], value=1)
        with self.assertRaises(ValueError):
            run("check", self.root, self.data, self.end)

    def test_missing_calendar_or_early_score(self):
        run("freeze", self.root, self.base, self.start)
        for rows in (self.cal[1:], self.cal + self.cal[:1]):
            with self.assertRaises(ValueError):
                calendar_window(rows, self.days[84])
        with self.assertRaises(ValueError):
            run("score", self.root, self.data, self.end.replace(hour=14), self.cal)
        del self.data[BENCHMARK_CODE][93]
        with self.assertRaises(ValueError):
            run("score", self.root, self.data, self.end, self.cal)

    @patch("swing.forward.PATHS", 3)
    def test_repeat_and_ignore_after_end(self):
        run("freeze", self.root, self.base, self.start)
        p = run("score", self.root, self.data, self.end, self.cal)
        saved = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(list(saved["inputs"]), self.days[85:145])
        self.data[BENCHMARK_CODE][-1] = replace(self.data[BENCHMARK_CODE][-1], c=1)
        self.assertEqual(p, run("score", self.root, self.data, self.end, self.cal))
        self.data[BENCHMARK_CODE][100] = replace(self.data[BENCHMARK_CODE][100], volume=1)
        with self.assertRaises(ValueError):
            run("score", self.root, self.data, self.end, self.cal)
