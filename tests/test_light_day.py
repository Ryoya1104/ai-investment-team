import json
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import light_day as light


class LightTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.client = light.Demo()
        self.day = self.client.now.date().isoformat()
        self.get = self.client._get

    def collect(self, clock=None):
        return light.collect(self.client, self.root, clock=clock or (lambda: self.client.now), min_stocks=30)

    def test_reuse_and_no_overwrite(self):
        with patch.object(self.client, "_get", wraps=self.get) as api:
            result = self.collect()
            self.assertEqual((api.call_count, result["usable"], result["stage"]),
                             (152, 31, "research_only"))
            self.assertEqual({r["ai"] for r in result["tasks"]}, {"trend", "breakout"})
            self.assertEqual(self.collect(), result)
            self.assertEqual(api.call_count, 154)
            file = self.root / "research" / f"{self.day}.json"
            first = file.read_bytes()
            old = sorted((self.root / "bars").glob("*.json"))[0]
            data = json.loads(old.read_text(encoding="utf8"))
            data["rows"][0]["AdjFactor"] = 0.5
            old.write_text(json.dumps(data), encoding="utf8")
            with self.assertRaisesRegex(ValueError, "既存の記録"):
                self.collect()
            self.assertEqual(file.read_bytes(), first)

    def test_closed_early_and_invalid_calendar(self):
        with patch.object(self.client, "_get", wraps=self.get) as api:
            with self.assertRaisesRegex(ValueError, "更新予定"):
                self.collect(lambda: self.client.now - timedelta(hours=1))
            self.assertEqual(api.call_count, 1)
        rows = self.get("/markets/calendar", {"from": str(self.client.now.date() - timedelta(days=249))})
        for flag in ("0", "3"):
            rows[-1]["HolDiv"] = flag
            with patch.object(self.client, "_get", return_value=rows):
                self.assertIsNone(self.collect())
        for invalid in (rows[1:], rows[:-1] + [rows[0]], rows[:-1] + [dict(rows[-1], HolDiv="9")]):
            with self.assertRaises(ValueError):
                light.sessions(invalid, self.client.now.date())
        self.assertFalse(list(self.root.iterdir()))

    def test_bad_snapshot_does_not_poison_retry(self):
        rows = self.get("/equities/bars/daily", {"date": self.day})
        self.assertEqual(rows[-1]["Code"], light.BENCHMARK_CODE)
        for bad in ([], rows[:-1], rows[1:], rows + [rows[0]],
                    *([dict(rows[0], **change)] + rows[1:] for change in (
                        {"Date": "2020-01-01"}, {"H": 0.01}, {"C": None}, {"Vo": -1},
                        {"Va": 1}, {"O": float("nan")}, {"AdjFactor": 0}))):
            with self.subTest(n=len(bad)), patch.object(self.client, "_get", side_effect=lambda p, q:
                    bad if p.endswith("daily") else self.get(p, q)):
                with self.assertRaises(ValueError):
                    self.collect()
                self.assertFalse(list(self.root.iterdir()))

    def test_interruption_and_no_trade(self):
        def interrupt(path, params):
            if path.endswith("daily") and params["date"] != self.day:
                raise OSError("offline")
            rows = self.get(path, params)
            if path.endswith("daily"):
                rows[0].update(dict.fromkeys(light.FIELDS))
            return rows

        with patch.object(self.client, "_get", side_effect=interrupt):
            with self.assertRaises(OSError):
                self.collect()
        self.assertFalse((self.root / "research").exists())
        with patch.object(self.client, "_get", wraps=self.get) as api:
            result = self.collect()
            self.assertEqual(api.call_count, 151)
            self.assertEqual(result["excluded"], ["10000"])
            self.assertEqual(result["usable"], 30)

    def test_date_rollover(self):
        times = iter([self.client.now, self.client.now + timedelta(days=1)])
        with self.assertRaisesRegex(ValueError, "日付が変わり"):
            self.collect(lambda: next(times))
        self.assertFalse((self.root / "research").exists())

    def test_missing_key(self):
        with patch.dict(os.environ, {"JQUANTS_API_KEY": ""}), patch("light_day.JQuantsClient") as client:
            with self.assertRaises(SystemExit), patch("sys.stderr"):
                light.main(["--today"])
            client.assert_not_called()
