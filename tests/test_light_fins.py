import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import light_fins as fins


class DisclosureTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.day = "2026-12-16"
        self.start = datetime.fromisoformat(self.day + "T18:00:00+09:00")
        self.night = self.start + timedelta(hours=6, minutes=30)
        self.row = dict(DiscDate=self.day, DiscTime="15:30:00", Code="111A0", DiscNo="12", OP="10")
        self.client = Mock()
        self.client._get.return_value = [self.row]

    def fetch(self, when):
        return fins.capture(self.client, self.root, self.day, clock=lambda: when)

    def read(self, when):
        return fins.as_of(self.root, self.day, when)

    def test_correction_not_visible_until_received(self):
        self.fetch(self.start)
        self.client._get.return_value = [dict(self.row, OP="18")]
        self.fetch(self.night)
        self.client._get.return_value = [dict(self.row, OP="25")]
        self.fetch(self.night + timedelta(minutes=10))
        self.assertEqual(self.client._get.call_count, 3)
        self.client.fins_summary.assert_not_called()
        self.assertIsNone(self.read(self.start - timedelta(seconds=1)))
        self.assertEqual(self.read(self.night - timedelta(seconds=1))["rows"][0]["OP"], "10")
        self.assertEqual(self.read(self.night)["rows"][0]["OP"], "18")
        self.assertEqual(self.read(self.night)["slot"], "overnight")
        self.assertEqual(self.read(self.night + timedelta(minutes=10))["rows"][0]["OP"], "25")

    def test_invalid_or_missing_not_published(self):
        for i, rows in enumerate(([], [self.row] * 2, [dict(self.row, DiscDate="2026-12-15")],
                                  [dict(self.row, DiscTime="18:01:00")], [dict(self.row, DiscNo="")])):
            self.client._get.return_value = rows
            with self.assertRaises(ValueError):
                self.fetch(self.start + timedelta(seconds=i))
        self.assertIsNone(self.read(self.night))

    def test_night_failure_keeps_evening_for_audit_only(self):
        self.fetch(self.start)
        self.assertEqual(self.read(self.night)["status"], "pending")
        self.client._get.return_value = []
        with self.assertRaises(ValueError):
            self.fetch(self.night)
        self.assertEqual(self.read(self.night)["status"], "empty")
        self.client._get.side_effect = OSError("offline")
        with self.assertRaises(OSError):
            self.fetch(self.night + timedelta(minutes=1))
        self.assertEqual(self.read(self.night + timedelta(minutes=1))["status"], "error")
        self.client._get.side_effect = None
        self.client._get.return_value = [self.row]
        self.fetch(self.night + timedelta(minutes=2))
        self.assertEqual(self.read(self.night + timedelta(minutes=2))["status"], "observed")
        self.assertEqual(self.read(self.night)["status"], "empty")
        self.assertEqual(self.read(self.start)["status"], "observed")

    def test_invalid_time(self):
        for t in [self.start - timedelta(seconds=1), self.start.replace(tzinfo=None)]:
            with self.assertRaises(ValueError):
                self.fetch(t)
        self.client._get.assert_not_called()
        for start, end in [(self.start, self.night), (self.night, self.start)]:
            times = iter([start, end])
            with self.assertRaises(ValueError):
                fins.capture(self.client, self.root, self.day, clock=lambda: next(times))
        self.assertIsNone(self.read(self.night))

    def test_same_instant_cannot_overwrite_and_tampering_blocks_read(self):
        self.fetch(self.start)
        self.client._get.return_value = [dict(self.row, OP="19")]
        with self.assertRaises(ValueError):
            self.fetch(self.start)
        self.assertEqual(self.read(self.night)["rows"][0]["OP"], "10")
        file = next(self.root.rglob("*.json"))
        doc = json.loads(file.read_text(encoding="utf-8"))
        doc["rows"][0]["OP"] = "21"
        file.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.read(self.night)

    def test_cli_check_is_offline(self):
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)), patch("light_fins.JQuantsClient") as api:
            with patch("builtins.print"):
                self.assertEqual(fins.main(["--date", self.day, "--as-of", self.night.isoformat()]), 1)
                fins.capture(self.client, self.root / "Autovest" / "jquants-light",
                             self.day, clock=lambda: self.start)
                self.assertEqual(fins.main(["--date", self.day, "--as-of", self.start.isoformat()]), 0)
                self.assertEqual(fins.main(["--date", self.day, "--as-of", self.night.isoformat()]), 2)
            api.assert_not_called()
