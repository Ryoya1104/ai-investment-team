import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import light_archive as archive
import light_review
from tests.test_light_history import DAY, START


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.at = START + timedelta(hours=2)

    def test_keep_original_and_index_only_latest_per_slot(self):
        first = archive.archive(self.root, DAY, self.at, "evening", "first")
        same = archive.archive(self.root, DAY, self.at, "evening", "next rendering")
        self.assertEqual(same, first)
        second = archive.archive(self.root, DAY, self.at + timedelta(minutes=2), "evening", "second")
        night = archive.archive(self.root, DAY, self.at + timedelta(hours=6), "overnight", "after")
        with patch("urllib.request.urlopen") as net:
            entries = archive.index(self.root, [DAY])
            net.assert_not_called()
        self.assertEqual(entries[0][:2], [DAY, "—"])
        self.assertNotIn(first.name, str(entries))
        self.assertIn(second.name, entries[0][2])
        self.assertIn(night.name, entries[0][3])
        self.assertIn("03/17 01:00", entries[0][3])
        self.assertEqual(first.read_text(), "first")
        self.assertEqual(archive.index(self.root, ["2026-03-17"]), [])

    def test_tampered_latest_is_not_replaced_by_previous_record(self):
        archive.archive(self.root, DAY, self.at, "evening", "one")
        later = self.at + timedelta(minutes=1)
        path = archive.archive(self.root, DAY, later, "evening", "two")
        path.write_text("unexpected")
        self.assertEqual(archive.index(self.root, [DAY]), [[DAY, "—", "照合不可", "—"]])
        with self.assertRaises(ValueError):
            archive.archive(self.root, DAY, later, "evening", "two")

    def test_no_path_from_untrusted_company_or_date(self):
        with self.assertRaises(ValueError):
            archive.archive(self.root, "../2026-03-16", self.at, "evening", "file")
        with self.assertRaises(ValueError):
            archive.archive(self.root, DAY, self.at, "../../dir", "file")
        self.assertIsNone(archive.reference(self.root, {"events": []}, DAY))
        text = light_review.page("<section></section>", (self.at, "evening"))
        self.assertIn("../latest.html", text)
        self.assertIn("保存版　夕方", text)
        self.assertNotIn("再読み込みで保存済み", text)
        self.assertNotIn("https:", text)

    def test_failed_receipt_not_archived(self):
        run = {"events": [dict(date=DAY, kind="links", status="error", packet={}),
                          dict(date=DAY, kind="prices", status="saved"),
                          dict(date=DAY, kind="roster", status="checked", study={})]}
        html = light_review.previous(self.root, (run, [{"day": DAY}]), "invalid")
        self.assertEqual(html, "")
        self.assertFalse((self.root / "reports").exists())
