import csv
import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from swing.forward import JST, run
from swing.rss import BACKFILL_COLUMNS
from swing.synthetic import make_market
from trial_schedule import deploy, job


class ScheduleTest(unittest.TestCase):
    def test_offline_deployment_and_conflicts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "in"
            target = Path(folder) / "local test"
            (root / "backfill").mkdir(parents=True)
            data = make_market(30, 85, 8)
            d = data["13060"][-1].date
            now = datetime.fromisoformat(d + "T17:00").replace(tzinfo=JST)
            plan = run("freeze", root, data, now)
            with (root / "backfill" / "base.csv").open("w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(BACKFILL_COLUMNS)
                for series in data.values():
                    for b in series:
                        writer.writerow([b.date, b.code, b.o, b.h, b.l, b.c, b.volume])
            cal = root / "days.json"
            future = [now + timedelta(days=i) for i in range(1, 100)]
            cal.write_text(json.dumps([dict(Date=str(day.date()), HolDiv=int(day.weekday() < 5))
                                       for day in future]), encoding="utf-8")
            args = (root, target, cal, hashlib.sha256(plan.read_bytes()).hexdigest(),
                    hashlib.sha256(cal.read_bytes()).hexdigest(), now)
            result = deploy(*args)
            self.assertEqual(result["name"], "Autovest-" + d)
            self.assertFalse(result["status"]["scored"])
            self.assertFalse((target / "logs").exists())
            self.assertEqual(deploy(*args), result)
            (target / "calendar.json").write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                deploy(*args)
            self.assertEqual((target / "calendar.json").read_text(encoding="utf-8"), "[]")

    @patch("trial_schedule.feed", side_effect=ValueError("incomplete"))
    def test_failed_run_logged(self, feed):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaises(ValueError):
                job(root, "a", "b", datetime(2026, 12, 16, 16, 30, tzinfo=JST), False)
            log = json.loads(next((root / "logs").glob("*.json")).read_text(encoding="utf-8"))
            self.assertFalse(log["completed"])
            self.assertEqual(log["error"], "incomplete")
