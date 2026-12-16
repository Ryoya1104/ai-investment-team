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
            data["rows"][0]["ExRT"] = "1"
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

    def test_rights_change_price_only_even_between_splits(self):
        def bar(day, factor, event):
            return light.checked_bar(dict(Date=f"2026-12-{day:02}", Code="11110", O=1000, H=1000,
                                          L=1000, C=1000, Vo=1000, Va=1000000,
                                          AdjFactor=factor, ExRT=event))

        def adjusted(*bars):
            return light.group_by_code(bars)["11110"]

        first, rights = bar(1, 1, None), bar(3, 0.8, "3")
        before = adjusted(first, rights)[0]
        self.assertEqual((before.ac, before.av), (800, 1000))
        mixed = adjusted(first, bar(2, 0.5, "1"), rights, bar(4, 2, "2"))
        self.assertEqual([(b.ac, b.av) for b in mixed],
                         [(800, 1000), (1600, 500), (2000, 500), (1000, 1000)])
        self.assertEqual(adjusted(*mixed), mixed)
        for invalid in ("9", None, 3):
            with self.assertRaisesRegex(ValueError, "権利落種類"):
                bar(5, 0.8, invalid)

    def test_diagnose_missing_and_empty_when_coverage_blocks(self):
        days = sorted(self.client.dates)[:4]

        def gaps(path, params):
            rows = self.get(path, params)
            if path.endswith("daily") and params["date"] in days:
                index = days.index(params["date"])
                if index == 0:
                    rows.pop(0)
                else:
                    rows[index].update(dict.fromkeys(light.FIELDS))
            return rows

        with patch.object(self.client, "_get", side_effect=gaps):
            with self.assertRaisesRegex(ValueError, "27/31"):
                self.collect()
        report = json.loads((self.root / "coverage" / f"{self.day}.json").read_text(encoding="utf8"))
        self.assertEqual(report["gaps"][days[0]], {"absent": ["10000"], "no_trade": []})
        self.assertEqual(report["gaps"][days[1]], {"absent": [], "no_trade": [list(self.client.market)[1]]})
        self.assertFalse((self.root / "research").exists())
        master = self.root / "master" / f"{self.day}.json"
        self.assertEqual(report["master_sha256"], light.hashlib.sha256(master.read_bytes()).hexdigest())

    def test_missing_key(self):
        with patch.dict(os.environ, {"JQUANTS_API_KEY": ""}), patch("light_day.JQuantsClient") as client:
            with self.assertRaises(SystemExit), patch("sys.stderr"):
                light.main(["--today"])
            client.assert_not_called()
