import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import light_review
from light_fins import stamp_id
from swing.forward import digest
from swing.local_day import JST
from swing.record_store import save_once


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = datetime(2026, 12, 16, 19, tzinfo=JST)
        self.day = self.now.date().isoformat()

    def record(self, stamp, events, *, complete=True):
        folder = self.root / "runs" / stamp_id(stamp)
        day = stamp.date().isoformat()
        save_once(folder / "start", day, dict(date=day), indent=2)
        if complete:
            rec = dict(date=day, finished=stamp.isoformat(), calls=1, seconds=0.5, events=events)
            save_once(folder, day, rec, indent=2)

    def test_once_per_day_and_late_recovery(self):
        self.record(self.now, [dict(kind="prices", date=self.day, status="error")])
        self.record(self.now + timedelta(hours=7), [
            dict(kind="prices", date=self.day, status="history_shortfall",
                 first_collection=True, later_day=True)])
        self.record(self.now + timedelta(hours=8), [
            dict(kind="prices", date=self.day, status="history_shortfall")])
        self.assertEqual(light_review.history(self.root)[1],
                         [dict(day=self.day, state="history_shortfall", when="後日回収")])
        self.assertIn("停止は1日", light_review.body(self.root))

    def test_last_twenty_dates_only(self):
        for i in range(23):
            stamp = self.now - timedelta(days=i)
            self.record(stamp, [dict(kind="prices", date=stamp.date().isoformat(),
                                     status="received", later_day=False)])
        _, rows = light_review.history(self.root)
        self.assertEqual(len(rows), 20)
        self.assertTrue(all(r["when"] == "当日取得" for r in rows))
        self.assertEqual(rows[0]["day"], self.day)

    def test_same_display_name_uses_code_for_navigation(self):
        data = dict(tasks=[], candidates=[dict(code=c, name="架空 & 会社", viewpoints=["trend"], selected=True)
                                         for c in ("12340", "123A0")])
        text = light_review.candidate_table(data, {"123A0": "01/10 公表", "12340": "決算は保留"})
        self.assertEqual(text.count("架空 &amp; 会社"), 2)
        for code in ("12340", "123A0"):
            self.assertEqual(text.count(f'href="#filing-{code}"'), 1)
        self.assertNotIn("href=", light_review.candidate_table(data))

    def test_display_and_clear_on_failure(self):
        created = self.now.isoformat()
        check = dict(kind="roster", date=self.day, status="checked", study=dict(created=created))
        self.record(self.now, [check, dict(kind="prices", date=self.day, status="history_shortfall")])
        audit = dict(expected=31, usable=27, excluded=4, no_trade=["1", "2", "3", "4"],
                     outside_roster=[], overlap=0)
        candidate = dict(code="11110", name="ABC<script>", viewpoints=["trend"], selected=True)
        data = dict(date=self.day, stage="comparison_only", created=created, cap=5, tasks=[],
                    candidates=[candidate], audit_sha256="test")
        save_once(self.root / "study", self.day, dict(data, checksum=digest(data)), indent=2)
        with patch("light_study.inputs", return_value=(audit, {}, "test")), \
                patch("urllib.request.urlopen") as network:
            path = light_review.publish(self.root)
            text = path.read_text(encoding="utf8")
            self.assertIn("ABC&lt;script&gt;", text)
            self.assertNotIn("<script>", text)
            self.assertIn("通常の候補作成は停止", text)
            self.record(self.now + timedelta(minutes=1), [])
            light_review.publish(self.root)
            self.assertNotIn("ABC", path.read_text(encoding="utf8"))
            self.record(self.now + timedelta(minutes=2), [], complete=False)
            with self.assertRaises(ValueError):
                light_review.publish(self.root)
            self.assertIn("非表示", path.read_text(encoding="utf8"))
            network.assert_not_called()
