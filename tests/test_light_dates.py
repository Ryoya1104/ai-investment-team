import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import light_dates as dates
import light_earnings_view as view
from tests.test_light_history import CODE, DAY, START, filing, seed


def plan(**changes):
    return dict(dict(Code=CODE, FQName="FY", FYE="0331",
                     PubDate="2026-03-10", SchDate="2026-04-28"), **changes)


def estimate(*rows, current=filing(), review=DAY):
    return dates.estimate(rows, current, DAY, review)


class DatesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.api = Mock()
        self.at = START
        self.clock = lambda: self.at
        seed(self.root)
        audit = patch("light_study.inputs", return_value=(None, None, "01"))
        audit.start()
        self.addCleanup(audit.stop)

    def refresh(self):
        return dates.refresh(self.api, self.root, DAY, clock=self.clock)

    def test_new_date_undecided_and_future_publication(self):
        changed = plan(PubDate="2026-03-12", SchDate="2026-05-01")
        future = plan(PubDate="2026-03-17", SchDate="2026-05-02")
        item = estimate(future, changed, plan())["upcoming"]
        self.assertEqual(len(item), 1)
        self.assertEqual((item[0]["SchDate"], item[0]["previous"]), ("2026-05-01", "2026-04-28"))
        unset = estimate(plan(), dict(changed, SchDate=""), future)
        self.assertEqual(unset["upcoming"], [])
        self.assertEqual(unset["undecided"][0]["FQName"], "FY")
        self.assertIn("未定", view.dates_text(dict(unset, status="observed", received=START.isoformat())))
        self.assertIn("確認できません", view.dates_text(dict(status="empty", received=START.isoformat())))
        self.assertFalse(estimate(plan(), review="2026-04-29")["upcoming"])

    def test_match_by_fiscal_end_quarter_and_publication(self):
        old = plan(FQName="3Q", PubDate="2026-01-03", SchDate="2026-02-02")
        self.assertEqual(estimate(old, plan())["match"], old["PubDate"])
        self.assertIsNone(estimate(dict(old, FYE="1231"))["match"])
        self.assertIsNone(estimate(dict(old, FQName="2Q"))["match"])
        self.assertIsNone(estimate(dict(old, PubDate="2026-02-03"))["match"])
        self.assertIsNone(estimate(old, dict(old, PubDate="2026-01-20", SchDate=""))["match"])
        self.assertEqual(estimate(old)["upcoming"], [])
        for end in ("2028-02-29", "2026-02-28"):
            self.assertEqual(dates.year_end(end), "0299")
        self.assertEqual(dates.year_end("2026-02-20"), "0220")

    def test_prior_year_is_not_change_and_prior_unknown_is_not_future(self):
        old = plan(PubDate="2025-03-06", SchDate="2025-04-30")
        result = estimate(plan(), old)
        self.assertIsNone(result["upcoming"][0]["previous"])
        self.assertFalse(estimate(dict(old, SchDate=""))["undecided"])
        self.assertEqual(len(estimate(plan(SchDate=""), current=None)["undecided"]), 1)

    def test_receive_once_per_target_and_no_use_before_receipt(self):
        self.api._get.return_value = [plan()]
        self.assertEqual(self.refresh(), {CODE: "observed"})
        self.at += timedelta(hours=10)
        self.assertEqual(self.refresh(), {CODE: "observed"})
        self.api._get.assert_called_once_with("/fins/earnings-date", {"code": CODE})
        before = START - timedelta(microseconds=1)
        self.assertIsNone(dates.as_of(self.root, DAY, CODE, before))
        record = dict(date=DAY, reviewed=self.at.isoformat(), entries=[dict(code=CODE, current=filing())])
        values = dates.attach(self.root, record)
        event = {"dates": dates.counts(values)}
        self.assertEqual(event["dates"]["scheduled"], 1)
        self.assertEqual(view.schedules(self.root, record, event), values)
        next(self.root.glob("earnings-dates/*/*/*/*.json")).write_bytes(b"{}")
        self.assertEqual(view.schedules(self.root, record, event), {})

    def test_invalid_or_failed_retries_empty_is_distinct(self):
        self.api._get.side_effect = [OSError(), [plan(Code="40400")], [plan(PubDate="2026-03-17")],
                                     [plan(), plan()], [plan(FYE="0431")], []]
        for status in ("error", "invalid", "invalid", "invalid", "invalid", "empty", "empty"):
            self.assertEqual(self.refresh(), {CODE: status})
            self.at += timedelta(minutes=1)
        self.assertEqual(self.api._get.call_count, 6)
