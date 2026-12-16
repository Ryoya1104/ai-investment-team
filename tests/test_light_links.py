import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import light_fins
import light_history
import light_links as links
from swing.forward import digest
from tests.test_light_history import DAY, CODE, START, filing, seed
from tests.test_light_results import prior


class LinksTest(unittest.TestCase):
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

    def daily(self, *rows):
        self.api._get.return_value = list(rows)
        light_fins.capture(self.api, self.root, DAY, clock=self.clock)

    def code(self, *rows):
        self.api._get.return_value = list(rows)
        return light_history.capture(self.api, self.root, DAY, CODE, clock=self.clock)

    def build(self):
        return links.build(self.root, DAY, self.at)

    def freeze(self):
        return links.freeze(self.root, DAY, self.clock)

    def test_zero_is_distinct_from_day_pending_empty_or_history_failure(self):
        self.assertIsNone(self.build()["entries"][0]["disclosures"])
        with self.assertRaises(ValueError):
            self.daily()
        self.code(filing())
        pending = self.build()
        self.assertEqual(pending["daily"]["status"], "empty")
        self.assertIn("当日開示あり 未確認", links.describe(pending))
        self.assertEqual(pending["entries"][0]["status"], "linked")
        self.at += timedelta(minutes=2)
        self.daily(filing(DiscDate=DAY, Code="10000"))
        self.assertEqual(self.build()["entries"][0]["status"], "pending")
        self.code()
        result = self.build()
        self.assertEqual(result["entries"][0]["status"], "empty")
        self.assertEqual(result["entries"][0]["disclosures"], [])
        self.assertIn("当日開示あり 0社", links.describe(result))

    def test_revision_is_disclosure_but_never_actual_and_conflict_is_held(self):
        revision = filing(DiscDate=DAY, DiscNo="230", DocType="EarnForecastRevision", OP="")
        self.daily(revision)
        self.code(prior(), filing(), dict(revision, OP="90"))
        self.assertEqual(self.build()["entries"][0]["status"], "conflict")
        self.at += timedelta(seconds=2)
        self.code(prior(), filing(), revision)
        item = self.build()["entries"][0]
        self.assertEqual(item["status"], "linked")
        self.assertEqual(item["current"]["DiscNo"], "11")
        self.assertEqual(item["disclosures"], item["subsequent"])

    def test_overnight_correction_replay_and_later_release_excluded(self):
        initial = filing(DiscDate=DAY)
        self.daily(initial)
        self.code(prior(), initial)
        start = self.at
        with patch("urllib.request.urlopen") as network:
            evening = self.freeze()
            network.assert_not_called()
        self.assertEqual(evening, self.freeze())
        self.assertEqual(evening["study_sha256"], digest(self.study))
        self.at += timedelta(hours=6)
        self.assertEqual(self.build()["entries"][0]["status"], "pending")
        self.assertIsNone(self.build()["entries"][0]["disclosures"])
        corrected = dict(initial, OP="0")
        self.daily(corrected)
        self.code(prior(), corrected, filing(DiscNo="32", DiscDate="2026-03-17", DiscTime="00:01:00"))
        overnight = self.freeze()
        self.assertEqual(overnight["entries"][0]["current"]["OP"], 0)
        self.assertEqual(overnight["entries"][0]["subsequent"], [])
        self.assertEqual(evening["entries"][0]["current"]["OP"], 20)
        self.assertEqual(links.read(self.root, DAY, start.isoformat(), digest(evening)), evening)
        self.assertEqual(len(list((self.root / "links").rglob("*.json"))), 2)
        with self.assertRaises(ValueError):
            links.read(self.root, DAY, start.isoformat(), digest(overnight))

    def test_missing_or_changed_source_blocks_reproduction(self):
        self.daily(filing(DiscDate=DAY, Code="10000"))
        self.code(prior(), filing())
        record = self.freeze()
        path = next((self.root / "fins-history").rglob("*.json"))
        raw = path.read_bytes()
        path.write_bytes(raw.replace(b"500", b"900"))
        with self.assertRaises(ValueError):
            links.read(self.root, DAY, self.at.isoformat(), digest(record))
        path.unlink()
        with self.assertRaises(ValueError):
            links.read(self.root, DAY, self.at.isoformat(), digest(record))
