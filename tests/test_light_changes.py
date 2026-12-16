import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import light_changes as changes
import light_earnings_view
import light_fins
import light_history
import light_links
import light_news
from tests.test_light_finance import revision
from tests.test_light_history import DAY, CODE, START, filing, seed
from tests.test_light_results import prior


class ChangesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.api = Mock()
        self.at = START + timedelta(hours=2)
        self.clock = lambda: self.at
        audit = patch("light_study.inputs", return_value=(None, None, "01"))
        audit.start()
        self.addCleanup(audit.stop)
        self.study = seed(self.root)
        self.display = dict(candidates=[dict(code=CODE, name="架空会社")])
        self.other = filing(Code="30200", DiscDate=DAY, DiscNo="103")

    def save(self, rows, daily=None):
        self.api._get.return_value = [self.other] if daily is None else daily
        if self.api._get.return_value:
            light_fins.capture(self.api, self.root, DAY, clock=self.clock)
        else:
            with self.assertRaises(ValueError):
                light_fins.capture(self.api, self.root, DAY, clock=self.clock)
        self.api._get.return_value = rows
        light_history.capture(self.api, self.root, DAY, CODE, clock=self.clock)
        return light_links.freeze(self.root, DAY, self.clock)

    def test_news_window_revisions_and_snapshot_isolation(self):
        rev = revision(DiscDate=DAY, DiscNo="<event>")
        old = filing(DiscDate="2026-03-09", FOP="55")
        boundary = filing(DiscDate="2026-03-10", DiscNo="15", DocType="DividendForecastRevision")
        evening = self.save([old, boundary, rev], [rev, self.other])
        first = light_news.build(self.root, evening)
        self.assertEqual(first["market"], {"guidance": 1, "statement": 1})
        events = first["entries"][CODE]["events"]
        self.assertEqual([e["number"] for e in events], ["<event>", "15"])
        self.assertIn("+53円", events[0]["fact"])
        self.assertEqual(events[0]["received"], self.at.isoformat())
        info = dict(disclosures=light_news.summary(first))
        render = lambda: light_earnings_view.disclosures(self.root, evening, info, self.display)
        self.assertIn("&lt;event&gt;", render())
        self.assertNotIn("<event>", render())
        self.at += timedelta(hours=6)
        changed = dict(rev, FOP="35")
        next_day = revision(DiscDate="2026-03-17", DiscTime="00:01:00", DiscNo="32")
        night = self.save([old, changed, next_day], [self.other, changed])
        later = light_news.build(self.root, night)
        self.assertEqual(light_news.summary(later)["events"], 1)
        self.assertIn("-20円", later["entries"][CODE]["events"][0]["fact"])
        self.assertEqual(first, light_news.build(self.root, evening))
        info["disclosures"] = light_news.summary(later)
        self.assertIn("照合を保留", render())

    def test_news_no_recent_conflict_and_daily_unavailable(self):
        data = light_news.build(self.root, self.save([filing()]))
        self.assertEqual(data["entries"][CODE]["status"], "no_recent")
        self.at += timedelta(minutes=1)
        conflict = light_news.build(self.root, self.save([filing(DiscDate=DAY)]))
        self.assertEqual(conflict["entries"][CODE]["reason"], "conflict")
        self.at += timedelta(hours=6)
        missing = light_news.build(self.root, self.save([filing()], []))
        self.assertIsNone(missing["market"])
        self.assertEqual(missing["entries"][CODE]["reason"], "day_unconfirmed")

    def test_equal_counts_and_same_id_correction(self):
        start = filing(DiscDate=DAY)
        end = dict(start, OP="200")
        evening = self.save([prior(), start], [self.other, start])
        self.assertEqual(changes.comparison(self.root, evening)["status"], "waiting")
        self.at += timedelta(hours=6)
        night = self.save([end, prior()], [end, dict(self.other, DiscNo="104")])
        result = changes.comparison(self.root, night)
        self.assertEqual(result["daily"]["modified"], [(CODE, "11")])
        self.assertEqual(result["daily"]["added"], [("30200", "104")])
        self.assertEqual(result["daily"]["removed"], [("30200", "103")])
        self.assertTrue(result["entries"][CODE]["impact"])
        text = light_earnings_view.changes(self.root, night, self.display)
        self.assertIn("直近決算・前年比較に変更あり", text)
        self.assertIn("同じ番号で内容変更 1件", text)

    def test_reorder_and_post_target_rows_are_not_changes(self):
        self.save([filing(), prior()])
        self.at += timedelta(hours=6)
        night = self.save([prior(), filing(), filing(DiscDate="2026-03-17", DiscTime="00:02:00", DiscNo="3")])
        diff = changes.comparison(self.root, night)
        self.assertFalse(any(diff["entries"][CODE].values()))
        self.assertIn("同じ内容", light_earnings_view.changes(self.root, night, self.display))

    def test_missing_is_not_unchanged(self):
        self.save([filing(), prior()])
        self.at += timedelta(hours=6)
        night = self.save([], [])
        diff = changes.comparison(self.root, night)
        self.assertIsNone(diff["daily"])
        self.assertIsNone(diff["entries"][CODE])
        text = light_earnings_view.changes(self.root, night, self.display)
        self.assertIn("未確認", text)
        self.assertNotIn("同じ内容", text)

    def test_change_to_older_period_only_and_inconsistent_inputs(self):
        extra = prior(DiscNo="90", DiscDate="2024-02-02", CurPerEn="2023-12-31")
        self.save([filing(), prior(), extra])
        self.at += timedelta(hours=6)
        night = self.save([filing(), prior()])
        diff = changes.comparison(self.root, night)
        self.assertFalse(diff["entries"][CODE]["impact"])
        self.assertEqual(diff["entries"][CODE]["removed"], [(CODE, "90")])
        with self.assertRaises(ValueError):
            changes.comparison(self.root, dict(night, study_sha256="wrong"))
        base_path = min((self.root / "links").rglob("*.json"))
        base_path.write_bytes(b"{}")
        self.assertIn("比較を保留", light_earnings_view.changes(self.root, night, self.display))

    def test_first_capture_after_midnight_has_no_evening(self):
        self.at += timedelta(hours=6)
        report = self.save([filing()])
        self.assertEqual(changes.comparison(self.root, report)["status"], "no_evening")
