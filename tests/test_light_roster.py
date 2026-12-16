import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import light_roster
from light_schedule import due_dates, run
from tests.test_light_schedule import Demo


class RosterTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.client = Demo()
        self.start = self.client.now.date()
        self.target = self.start.isoformat()

    def check(self):
        return run(self.client, self.root, self.start, clock=lambda: self.client.now, min_stocks=29)

    def test_distinct_no_trade_unlisted_missing_and_overlap(self):
        days = list(self.client.dates)
        get = self.client._get
        codes = list(self.client.market)

        def response(path, params):
            rows = get(path, params)
            day = params.get("date")
            if path.endswith("/daily"):
                if day == days[0]:
                    rows.pop(0)
                if day == days[1]:
                    rows[0].update(dict.fromkeys(light_roster.daily.FIELDS))
                    rows.pop(1)
            if path.endswith("/master") and day == days[0]:
                rows.pop(0)
            return rows

        with patch.object(self.client, "_get", side_effect=response):
            self.assertEqual(self.check()[-1]["status"], "review")
        saved = json.loads((self.root / "audit" / f"{self.target}.json").read_text(encoding="utf8"))
        self.assertEqual(saved["no_trade"], [codes[0]])
        self.assertEqual(saved["outside_roster"], [codes[0]])
        self.assertEqual(saved["missing_listed"], [codes[1]])
        self.assertEqual(saved["unresolved"], {days[1]: [codes[1]]})
        self.assertFalse((self.root / "study").exists())
        self.assertEqual((saved["overlap"], saved["excluded"], saved["usable"]), (1, 2, 29))
        self.assertEqual(self.check()[-1]["status"], "review")

    def test_incomplete_master_recovers_and_changed_price_fails_verification(self):
        get = self.client._get

        def interruption(path, params):
            if path.endswith("/master") and params["date"] != self.target:
                raise OSError("interrupted")
            return get(path, params)

        with patch.object(self.client, "_get", side_effect=interruption):
            self.assertEqual(self.check()[-1]["status"], "error")
        self.assertFalse((self.root / "audit").exists())
        self.assertEqual(self.check()[-1]["status"], "checked")
        price = next((self.root / "bars").glob("*.json"))
        price.write_bytes(price.read_bytes() + b" ")
        _, calendar = due_dates(self.client, self.client.now, self.start)
        with self.assertRaisesRegex(ValueError, "履歴検査"):
            light_roster.audit(self.client, self.root, self.target, calendar,
                               lambda: self.client.now, min_stocks=29)

    def test_report_distinguishes_incomplete_run_and_offline_review(self):
        read = lambda: light_roster.report(self.root, lambda: self.client.now)
        self.assertIn("まだ", read())
        folder = self.root / "runs" / "test"
        light_roster.save_once(folder / "start", self.target, {"date": self.target}, indent=2)
        self.assertIn("中断中", read())
        events = self.check()
        rec = dict(date=self.target, finished=self.client.now.isoformat(), calls=301,
                   seconds=100, events=events, status="ok")
        light_roster.save_once(folder, self.target, rec, indent=2)
        calls = self.client.calls
        self.assertIn("31 / 31", read())
        self.assertIn("要確認の行 0件", read())
        self.assertEqual(calls, self.client.calls)
