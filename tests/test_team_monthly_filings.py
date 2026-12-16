from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import unittest

from swing.forward import JST, digest
import team_monthly_filings as filings
from tests.test_light_finance import annual, revision
from tests.test_light_history import CODE, START, filing
from tests.test_light_results import prior
from tests.test_team_history_trial import source


def snapshot(rows):
    return dict(code=CODE, status="observed", received=START.isoformat(), rows=rows)


def sample():
    raw = source()
    packet = next(iter(raw["packets"].values()))
    packet["rows"]["S01"]["code"] = CODE
    dates = ["2026-02-02", "2026-03-06"]
    return dict(date=dates[-1], packets={d: dict(packet, date=d) for d in dates}, calendar=dates,
                overlap=dates[:1])


class MonthlyFilingsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "research"
        self.archive = Path(tmp.name) / "archive"
        self.data = sample()
        self.day = self.data["date"]
        self.spec = filings.plan(self.data, self.day)
        self.client = Mock()
        self.clock = lambda: START
        self.rows = [prior(), annual(), filing(FOP="130", MatChgSub="true", CFO="-6"),
                     revision(DiscTime="15:30:00", DiscNo="5"),
                     revision(DiscTime="15:30:01", DiscNo="4", FOP="950"),
                     filing(DiscDate="2026-03-09", DiscNo="3", OP="100")]
        self.client._get.return_value = self.rows

    def test_cutoff_same_year_previous_and_notes(self):
        record = snapshot(self.rows)
        signs, missing, support = filings.observations(self.day, CODE, record)
        self.assertEqual(missing, {})
        self.assertEqual(signs, dict(F1=1, F2=1, F3=-1, F4=-1, F5=0, N2=0))
        self.assertEqual(support["notes"], ["MatChgSub"])
        self.assertEqual([r["DiscNo"] for r in support["recent"]], ["5"])
        self.assertEqual(support["summary"]["current"]["OP"], 20)
        self.assertEqual(support["facts"]["outlook"]["delta"], -22)
        self.assertEqual(support["received"], START.isoformat())
        for rows in (self.rows[:-2], self.rows[::-1]):
            self.assertEqual(filings.observations(self.day, CODE, snapshot(rows)), (signs, missing, support))
        early = filings.observations("2026-02-02", CODE, record)
        self.assertEqual(early[0]["F4"], 1)
        self.assertEqual(early[0]["N1"], 0)
        self.assertNotIn("N2", early[0])

    def test_wrong_source_and_missing_or_ambiguous(self):
        for row in (filing(Code="92000"), filing(DiscDate="2026-03-17"), filing(DiscTime="27:01:10")):
            with self.assertRaises(ValueError):
                filings.observations(self.day, CODE, snapshot([row]))
        with self.assertRaises(ValueError):
            filings.observations("2026-03-17", CODE, snapshot(self.rows))
        ambiguous = snapshot([filing(), filing(DiscNo="9"), prior()])
        signs, missing, info = filings.observations(self.day, CODE, ambiguous)
        self.assertEqual((signs, missing["news"], info["reason"]), ({}, "no_recent", "ambiguous"))
        empty = dict(snapshot([]), status="empty")
        signs, missing, _ = filings.observations(self.day, CODE, empty)
        self.assertFalse(signs)
        self.assertEqual(set(missing), {"fundamental", "news"})
        self.assertEqual(missing["news"], "insufficient")
        no_period = filings.observations(self.day, CODE, snapshot([filing(), revision(DocType="Other")]))
        self.assertEqual(no_period[1], dict(fundamental="no_period", news="unknown_type"))
        for age, included in [(6, True), (7, False)]:
            at = (datetime.fromisoformat(self.day)-timedelta(days=age)).date().isoformat()
            signs, _, _ = filings.observations(self.day, CODE, snapshot([revision(DiscDate=at)]))
            self.assertEqual("N2" in signs, included)

    def test_single_issue_across_dates_frozen_replay_and_changes(self):
        before = digest(self.data)
        args = self.folder, self.archive, self.spec, self.clock
        filings.obtain(*args, self.client)
        with patch("subprocess.run", side_effect=AssertionError):
            filings.obtain(*args, self.client)
            other = self.folder / "other"
            filings.obtain(other, *args[1:], self.client)
            self.client._get.assert_called_once_with("/fins/summary", {"code": CODE})
            items = self.folder, self.data, self.archive, self.day
            result = filings.restore(*items, save=True)
            self.assertEqual(filings.restore(*items), result)
            self.assertEqual(digest(self.data), before)
        for d, p in result["packets"].items():
            self.assertEqual(p["notes"], {"S01": ["MatChgSub"]})
            current = p["rows"]["S01"]["research"]
            old = self.data["packets"][d]["rows"]["S01"]["research"]
            self.assertEqual(old["screen"], current["screen"])
            self.assertTrue(old["signals"].items() <= current["signals"].items())
        with self.assertRaises(ValueError):
            filings.obtain(*args, self.client)
        changed = deepcopy(self.data)
        changed["packets"][self.day]["rows"]["S01"]["code"] = "12340"
        with self.assertRaises(ValueError):
            filings.restore(self.folder, changed, self.archive, self.day)
        next(self.archive.rglob("*.json")).unlink()
        with self.assertRaises(ValueError):
            filings.restore(*items)

    def test_retry_only_failed_capture(self):
        self.client._get.side_effect = [ConnectionError(), self.rows]
        with self.assertRaises(ValueError):
            filings.obtain(self.folder, self.archive, self.spec, self.clock, self.client)
        self.assertFalse((self.folder / "audit").exists())
        later = lambda: START+timedelta(minutes=1)
        filings.obtain(self.folder, self.archive, self.spec, later, self.client)
        self.assertEqual(self.client._get.call_count, 2)
        with self.assertRaises(ValueError):
            filings.plan(self.data, "2025-01-01")
