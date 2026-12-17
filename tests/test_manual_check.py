import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import manual_check as book
import manual_records
from swing.forward import JST

DAY = "2026-12-17"


class ManualCheckTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)/"paper-light"
        self.path = book.location(self.home)
        book.initialize(self.path)
        self.at = datetime(2026,12,17,21,tzinfo=JST)

    def current(self):
        return book.read(self.path,DAY)

    def add(self, action, code="123A", price="", fee="", until="", day=DAY, version=None):
        return book.append(self.path,DAY,self.current()["version"] if version is None else version,
                           dict(action=action,code=code,price=price,fee=fee,until=until,day=day))

    def test_evening_registration_stays_blocked_after_midnight(self):
        self.add("pending")
        tomorrow = "2026-12-18"
        state = book.read(self.path, tomorrow)
        self.assertEqual(state["status"], "pending")
        self.assertTrue(state["blocked"])
        with self.assertRaises(ValueError):
            book.append(self.path, tomorrow, state["version"],
                        dict(action="pending", code="123A", day=tomorrow, price="", fee="", until=""))
        self.assertEqual(book.read(self.path, tomorrow)["count"], 1)

    def test_confirmation_expiry_pnl_and_stop(self):
        self.assertFalse(self.current()["blocked"])
        self.add("pending")
        self.assertTrue(self.current()["blocked"])
        self.add("buy",price="500",fee="55")
        until = self.add("cover",until="2026-12-18")
        self.assertEqual(until["status"],"covered")
        self.assertEqual(book.read(self.path,"2026-12-18")["status"],"held")
        self.assertTrue(self.add("alert")["blocked"])
        closed = self.add("sell",price="451.10",fee="55")
        self.assertEqual(closed["realized"],-5000)
        self.assertTrue(closed["freeze"])
        self.assertTrue(closed["blocked"])

    def test_duplicate_stale_window_and_cancellation(self):
        self.add("pending")
        for event in ("pending","sell","cover"):
            with self.assertRaises(ValueError):
                self.add(event)
        with self.assertRaises(ValueError):
            self.add("cancel",version="")
        with self.assertRaises(ValueError):
            self.add("cancel",code="124A")
        self.assertEqual(self.current()["count"],1)
        self.assertFalse(self.add("cancel")["blocked"])
        with self.assertRaises(ValueError):
            self.add("pending")

    def test_invalid_fees_dates_and_excess_logged(self):
        self.add("pending")
        for fee in ("", "-1", "NaN", "0.001", "1e2"):
            with self.assertRaises(ValueError):
                self.add("buy",price="900",fee=fee)
        with self.assertRaises(ValueError):
            self.add("cancel",day="2026-12-18")
        self.assertTrue(self.add("buy",price="1000",fee="1")["freeze"])
        with self.assertRaises(ValueError):
            self.add("cancel")
        self.assertTrue(self.add("sell",price="1001",fee="0")["freeze"])

    def test_missing_or_modified_store_fails_closed(self):
        self.add("pending")
        with sqlite3.connect(self.path) as conn:
            conn.execute("DELETE FROM events")
        conn.close()
        self.assertTrue(book.summary(self.home,self.at)["error"])
        self.path.unlink()
        self.assertTrue(book.summary(self.home,self.at)["blocked"])
        self.assertFalse(self.path.exists())

    def test_init_does_not_overwrite_and_book_stays_separate(self):
        self.add("pending")
        with self.assertRaises(FileExistsError):
            book.initialize(self.path)
        self.assertFalse(self.home.exists())
        with patch("paper_daily.installed_cli",side_effect=AssertionError) as cli, \
             patch("paper_daily.process") as process:
            manual_records.refresh(self.home,DAY)
            cli.assert_not_called()
            process.assert_not_called()
        self.assertFalse((self.home/"journal").exists())
        self.assertEqual(self.current()["count"],1)
        self.assertIn("123A",(self.home/"dashboard.html").read_text(encoding="utf-8"))
