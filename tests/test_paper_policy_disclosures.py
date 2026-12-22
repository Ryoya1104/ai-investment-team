from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

import light_fins
import paper_policy_disclosures as notices
import paper_policy_replay as replay
import paper_policy_risk as risk
from paper_book import moment
from tests.test_light_history import filing


class DisclosureTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.samples = list(replay.demo())
        self.days = [s[0] for s in self.samples]
        self.record = filing(Code="33330", DiscDate=self.days[1], DiscTime="15:30:00")

    def capture(self, rows, when):
        api = Mock()
        api._get.return_value = rows
        light_fins.capture(api, self.root, rows[0]["DiscDate"], clock=lambda: when)

    def result(self):
        report = replay.compare(self.samples)
        verified = risk.analyze(report, self.samples)
        result = notices.inspect(self.root, verified, self.samples)
        return result["accounts"]["value"]["lead"]

    def test_multiple_records_one_loss_and_next_open_excluded(self):
        self.capture([self.record, dict(self.record, DiscNo="12", DiscTime="18:00:00")],
                     moment(self.days[2], 8, 59))
        self.capture([dict(self.record, Code="11110")], moment(self.days[2], 9))
        result = self.result()
        group = result["groups"]["reported"]
        self.assertEqual(group["orders"], 1)
        self.assertEqual(group["losses"], 1)
        self.assertEqual(group["net"], -1209.4)
        self.assertEqual(group["shortfall_yen"], 599.7)
        self.assertEqual(group["multiple"], 1)
        self.assertEqual(len(result["orders"][0]["events"]), 2)
        self.assertTrue(result["orders"][0]["before_gap"])

    def test_morning_missing_evening_and_failure_are_not_clean(self):
        self.assertEqual(self.result()["groups"]["unverified"]["orders"], 1)
        self.capture([self.record], moment(self.days[1], 21))
        self.assertEqual(self.result()["groups"]["unverified"]["orders"], 1)
        self.capture([self.record], moment(self.days[2], 7))
        light_fins.record_failure(self.root, self.days[1], moment(self.days[2], 8), "error")
        self.assertEqual(self.result()["groups"]["unverified"]["orders"], 1)

    def test_daytime_and_other_company_do_not_count(self):
        self.capture([dict(self.record, DiscTime="15:29:59"),
                      dict(self.record, Code="11110", DiscNo="12")], moment(self.days[2], 7))
        result = self.result()
        self.assertEqual(result["groups"]["not_found"]["orders"], 1)
        self.assertFalse(result["orders"][0]["before_gap"])
        self.assertEqual(len(result["orders"]), 1)

    def test_no_future_session_for_open_position(self):
        self.samples = self.samples[:2]
        self.capture([self.record], moment(self.days[2], 7))
        row = self.result()
        self.assertEqual(row["groups"]["no_night"]["net"], 295)
        self.assertEqual(row["orders"][0]["events"], [])

    def test_changed_snapshot_stops_review(self):
        self.capture([self.record], moment(self.days[2], 7))
        path, = (self.root/"fins").rglob("*.json")
        path.write_text(path.read_text().replace("15:30:00", "17:30:00"))
        with self.assertRaises(ValueError):
            self.result()
