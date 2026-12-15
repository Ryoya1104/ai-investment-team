import hashlib
import json
import tempfile
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from tests import test_forward_intake as example
from trial_feed import column, extract, feed


class TrialFeedTest(unittest.TestCase):
    def setUp(self):
        f = example.IntakeTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.f = f
        calendar = f.root / "calendar.json"
        calendar.write_text(json.dumps(f.cal), encoding="utf-8")
        plan = next((f.root / "protocol").glob("*.json"))
        self.args = (f.root, calendar, hashlib.sha256(plan.read_bytes()).hexdigest(),
                     hashlib.sha256(calendar.read_bytes()).hexdigest())

    @patch("trial_feed.fetch")
    def test_no_contact(self, fetch):
        f = self.f
        friday = next(n for n in range(85, 100) if f.at(n).weekday() == 4)
        for now in (f.start, f.at(85).replace(hour=15, minute=59),
                    f.at(friday) + timedelta(days=1), f.end + timedelta(days=1)):
            feed(*self.args, now, live=True)
        feed(*self.args, f.at(85))
        with self.assertRaises(ValueError):
            feed(*self.args[:2], "wrong", self.args[3], f.at(85), live=True)
        with self.assertRaises(ValueError):
            feed(*self.args[:3], "wrong", f.at(85), live=True)
        fetch.assert_not_called()

    @patch("trial_feed.fetch")
    def test_retry_then_skip(self, fetch):
        f = self.f
        fetch.side_effect = lambda codes, day, output: f.write(output, f.rows(84, 85))
        with self.assertRaises(ValueError):
            feed(*self.args, f.at(86), live=True)
        self.assertFalse((f.root / "sessions").exists())
        fetch.side_effect = lambda codes, day, output: f.write(output, f.rows(84, 86))
        for _ in range(2):
            self.assertEqual(feed(*self.args, f.at(86), live=True)["saved"], 2)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(fetch.call_args.args[:2], (set(f.series), f.days[86]))

    def test_reject_unexpected_formulas(self):
        self.assertEqual([column(i) for i in (1, 26, 27, 216)], ["A", "Z", "AA", "HH"])
        with tempfile.TemporaryDirectory() as tmp:
            book = Path(tmp) / "bad.xlsx"
            with zipfile.ZipFile(book, "w") as z:
                z.writestr("xl/worksheets/sheet1.xml", '<sheet><c r="A5"><f>OTHER()</f></c></sheet>')
            with self.assertRaisesRegex(ValueError, "式または項目"):
                extract(book, {"13060"}, Path(tmp) / "trial.csv")
