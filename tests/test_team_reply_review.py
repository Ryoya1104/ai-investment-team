import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import team_reply_review as review


class ReviewTest(unittest.TestCase):
    def test_original_high_and_rolling_are_different(self):
        result = dict(status="observed", weak=[-1], support=[1], original_high=[1], together=True,
                      crossed=None, lost="2026-04-03")
        entry = dict(left="B1", right="B2", outcome=result)
        row = review.both(entry)
        self.assertIn("両方が残る", row)
        self.assertIn("高値未満", row)
        self.assertIn("当初の高値との比較　上回る", row)
        self.assertIn("2026-04-03", row)
        for state in ["not_due", "missing", "incomplete"]:
            self.assertNotIn("両方が残る", review.both(dict(entry, outcome=dict(status=state))))
        report = dict(status="filing", weak=dict(status="notes"), support=dict(status="different_year"))
        mixed = review.both(dict(left="F2", right="F4", outcome=report))
        self.assertIn("対象年が異なる", mixed)
        self.assertIn("比較を保留", mixed)

    def test_missing_duplicate_changed_company_and_late(self):
        row = dict(day="d", code="12340", label="S01", left="B1", right="B2", response="限定的・B2")
        packets = {"d": dict(rows={"S01": dict(code="12340")})}
        source = dict(daily={"d": {"S01": dict(issues={"B1": dict(category="限定的", response="限定的・B2")})}})
        data = dict(horizons={h: dict(rows=[row]) for h in review.HORIZONS})
        expected = {("d", "S01", "B1"): {k: row for k in review.HORIZONS}}
        self.assertEqual(review.link_pairs(data, source, packets), expected)
        for records in ([], [row, row], [dict(row, code="00000")], [dict(row, right="B3")]):
            data["horizons"]["5"]["rows"] = records
            with self.assertRaises(ValueError):
                review.link_pairs(data, source, packets)
        day = dict(companies={"S01": None}, benchmark_pct=3, last="d2")
        report = dict(horizons={"1": dict(daily={"d": day}, not_due=[]), "5": dict(not_due=["d"])})
        self.assertEqual(review.price("d", "S01", "1", report)[1:], ["欠測", "+3.00%", "比較外"])
        self.assertEqual(review.price("d", "S01", "5", report)[1], "未到来")

    def test_priority_and_no_overwrite(self):
        keys = ["variable", "added", "first_only", "unchanged"]
        self.assertEqual(sorted(keys, key=lambda k: review.order(dict(reply=k))),
                         ["added", "first_only", "variable", "unchanged"])
        with tempfile.TemporaryDirectory() as t, patch.object(review, "private_folder"):
            dest = Path(t) / "one.html"
            dest.write_text("existing")
            with self.assertRaises(SystemExit):
                review.main(["--out", str(dest), "--from-month", "2026-01-01", "--as-of", "2026-02-20",
                             "--folder", t, "--snapshot", "2026-02-20", "--archive", t])
            self.assertEqual(dest.read_text(), "existing")
