from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from split_audit import adjusted_match, audit
from weekly_review import history


class SplitAuditTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.base = Path(td.name)
        self.root = self.base / "original"
        folder = self.root / "backfill"
        folder.mkdir(parents=True)
        dates = ["2025-03-28", "2025-03-31", "2025-04-01", "2025-04-02"]
        rows = [f"{d},{c},100,115,90,110,10000" for d in dates for c in ("13060", "11110")]
        (folder / "test.csv").write_text("date,code,open,high,low,close,volume\n" + "\n".join(rows),
                                         encoding="utf-8")
        self.split = self.root / "splits.csv"
        self.event = dict(code="11110", ex_date=dates[2], ratio=2)
        self.ref = dict(start=dates[0], end=dates[-1], symbols=["11110", "13060"], quarters=[
            dict(quarter="2025-Q1", source="https://example.org/a", sha256="a"*64, events=[]),
            dict(quarter="2025-Q2", source="https://example.org/b", sha256="b"*64, events=[self.event])])

    def test_missing_detected_no_change_to_existing_source_or_protocol(self):
        private = self.root / "protocol" / "do-not-copy.json"
        private.parent.mkdir()
        private.write_bytes(b"untouched")
        destination = self.base / "research"
        original = history(self.root)
        result = audit(self.root, self.ref, destination)
        self.assertEqual(result["differences"], [
            dict(code="11110", ex_date="2025-04-01", observed=None, expected=2, reason="missing")])
        self.assertFalse(self.split.exists())
        self.assertEqual(private.read_bytes(), b"untouched")
        self.assertEqual({p.name for p in destination.iterdir()}, {"backfill", "splits.csv"})
        self.assertEqual(history(self.root), original)
        revised = history(destination)
        self.assertEqual(revised["11110"][0].c, 220)
        self.assertEqual(revised["11110"][2].c, 110)
        self.assertTrue(adjusted_match(original, revised))
        again = audit(destination, self.ref)
        self.assertEqual(again["differences"], [])
        self.assertEqual(again["data"], result["verified_copy"])
        self.assertNotEqual(again["data"], result["data"])

    def test_wrong_ratio_and_extra_event(self):
        self.split.write_text("code,ex_date,ratio\n1111,2025-04-01,3\n1111,2025-03-31,2\n", encoding="utf-8")
        report = audit(self.root, self.ref)
        self.assertEqual([d["reason"] for d in report["differences"]], ["extra", "ratio"])
        self.assertEqual(report["differences"][1]["observed"], 3)

    def test_invalid_reference_or_coverage_is_rejected(self):
        for key, value in (("symbols", ["11110"]), ("start", "2025-03-31"),
                           ("quarters", self.ref["quarters"][1:]), ("quarters", self.ref["quarters"]*2)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit(self.root, dict(self.ref, **{key: value}))
        for changes in (dict(source="file:///private"), dict(sha256="missing"),
                        dict(events=[self.event]*2), dict(events=[dict(self.event, code="22220")]),
                        dict(events=[dict(self.event, ex_date="2025-03-31")]),
                        dict(events=[dict(self.event, ratio=float("nan"))])):
            ref = deepcopy(self.ref)
            ref["quarters"][1].update(changes)
            with self.assertRaises(ValueError):
                audit(self.root, ref)

    def test_no_overwrite_or_write_below_source(self):
        for location in (self.root, self.root / "copy", self.base):
            with self.assertRaises(ValueError):
                audit(self.root, self.ref, location)
        self.assertFalse((self.root / "copy").exists())

    def test_removing_last_spurious_event_needs_no_empty_csv(self):
        self.split.write_text("code,ex_date,ratio\n1111,2025-04-01,3\n", encoding="utf-8")
        self.ref["quarters"][1]["events"] = []
        destination = self.base / "clean"
        result = audit(self.root, self.ref, destination)
        self.assertEqual(result["differences"][0]["reason"], "extra")
        self.assertFalse((destination / "splits.csv").exists())
        self.assertEqual(audit(destination, self.ref)["observed"], 0)
