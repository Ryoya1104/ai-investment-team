import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import light_fins
import light_history as history
from swing.forward import JST, digest
from swing.record_store import save_once

DAY = "2026-03-16"
CODE = "101A0"
START = datetime(2026, 3, 16, 17, tzinfo=JST)


def filing(**changes):
    return dict(dict(Code=CODE, DiscDate="2026-02-02", DiscTime="15:00:00", DiscNo="11",
                     DocType="3QFinancialStatements_Consolidated_JP", CurPerType="3Q",
                     CurPerSt="2025-04-01", CurPerEn="2025-12-31",
                     CurFYSt="2025-04-01", CurFYEn="2026-03-31",
                     Sales="500", OP="20", NP="8"), **changes)


def seed(root, codes=(CODE,)):
    data = dict(date=DAY, stage="comparison_only", audit_sha256="01",
                created=START.isoformat(), labels={"A": codes[0]} if codes else {},
                candidates=[{"code": c, "selected": i == 0} for i, c in enumerate(codes)])
    save_once(root / "study", DAY, dict(data, checksum=digest(data)), indent=2)
    return data


class HistoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.api = Mock()
        self.at = START
        self.clock = lambda: self.at
        self.api._get.return_value = [filing()]
        audit = patch("light_study.inputs", return_value=(None, None, "01"))
        audit.start()
        self.addCleanup(audit.stop)

    def capture(self):
        return history.capture(self.api, self.root, DAY, CODE, clock=self.clock)

    def read(self, at):
        return history.as_of(self.root, DAY, CODE, at)

    def refresh(self):
        return history.refresh(self.api, self.root, DAY, clock=self.clock)

    def test_as_of_includes_receipt_and_does_not_merge_removed_rows(self):
        self.api._get.return_value = [filing(), filing(DiscNo="10", DiscDate="2026-01-31")]
        first = self.capture()
        self.api._get.assert_called_once_with("/fins/summary", {"code": CODE})
        self.assertIsNone(self.read(START - timedelta(microseconds=1)))
        self.at += timedelta(hours=1)
        self.api._get.return_value = [filing(OP="0")]
        after = self.capture()
        self.assertEqual(self.read(START), first)
        self.assertEqual(self.read(self.at), after)
        self.assertEqual([r["OP"] for r in after["rows"]], ["0"])
        with self.assertRaises(ValueError):
            self.read(START.replace(tzinfo=None))

    def test_failure_replaces_availability_without_logging_messages(self):
        self.capture()
        for row in [filing(Code="101A1"), filing(DiscDate="2026-03-17"), filing(DocType=""),
                    filing(DiscTime="16:02"), filing(DiscNo=""), None]:
            self.at += timedelta(seconds=1)
            self.api._get.return_value = [row]
            self.assertEqual(self.capture()["status"], "invalid")
        self.at += timedelta(seconds=1)
        self.api._get.return_value = [filing(), filing(DiscDate="2026-01-01")]
        self.assertEqual(self.capture()["status"], "invalid")
        self.at += timedelta(seconds=1)
        self.api._get.return_value = []
        self.assertEqual(self.capture()["status"], "empty")
        self.at += timedelta(seconds=1)
        self.api._get.side_effect = OSError("not-in-log")
        self.assertEqual(self.capture()["status"], "error")
        self.assertEqual(self.read(self.at)["rows"], [])
        for path in self.root.rglob("*.json"):
            self.assertNotIn("not-in-log", path.read_text(encoding="utf8"))

    def test_reuse_until_update_band_or_new_daily_reception(self):
        seed(self.root)
        self.assertEqual(self.refresh(), {CODE: "observed"})
        self.refresh()
        self.assertEqual(self.api._get.call_count, 1)
        self.at += timedelta(hours=2)
        self.refresh()
        self.assertEqual(self.api._get.call_count, 2)
        self.at += timedelta(minutes=3)
        other = Mock()
        other._get.return_value = [filing(DiscDate=DAY, Code="11000")]
        light_fins.capture(other, self.root, DAY, clock=self.clock)
        self.refresh()
        self.refresh()
        self.assertEqual(self.api._get.call_count, 3)
        self.at += timedelta(hours=6)
        self.refresh()
        self.assertEqual(self.api._get.call_count, 4)

    def test_one_failure_does_not_block_others_and_only_retries_failure(self):
        seed(self.root, [CODE, "11000"])
        self.api._get.side_effect = [OSError(), [filing(Code="11000")], [filing()]]
        self.assertEqual(self.refresh(), {CODE: "error", "11000": "observed"})
        self.at += timedelta(seconds=1)
        self.assertEqual(self.refresh(), {CODE: "observed", "11000": "observed"})
        self.assertEqual(self.api._get.call_count, 3)

    def test_reject_future_study_or_modified_source_before_calling(self):
        seed(self.root)
        self.at -= timedelta(seconds=1)
        with self.assertRaises(ValueError):
            self.refresh()
        self.at = START
        path = next((self.root / "study").glob("*.json"))
        path.write_bytes(path.read_bytes().replace(b"101A0", b"101A1"))
        with self.assertRaises(ValueError):
            self.refresh()
        self.api._get.assert_not_called()

    def test_tampered_received_time_and_content(self):
        data = self.capture()
        path = next(self.root.rglob("*.json"))
        data["received"] = (START + timedelta(seconds=1)).isoformat()
        path.write_text(json.dumps(dict(data, checksum=digest(data))), encoding="utf8")
        with self.assertRaises(ValueError):
            self.read(START + timedelta(minutes=1))
        path.write_text(json.dumps(dict(data, checksum="modified")), encoding="utf8")
        with self.assertRaises(ValueError):
            self.read(START)
