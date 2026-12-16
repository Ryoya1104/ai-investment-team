import hashlib
import json
import unittest
from unittest.mock import patch

from forward_intake import intake
from light_compare import compare
from tests import test_forward_intake as example


class CompareTest(unittest.TestCase):
    def setUp(self):
        f = self.f = example.IntakeTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        cal = f.root / "calendar.json"
        cal.write_text(json.dumps(f.cal), encoding="utf-8")
        plan = next((f.root / "protocol").glob("*.json"))
        light = f.root / "light"
        self.folder = light / "bars"
        self.folder.mkdir(parents=True)
        self.args = (f.root, light, hashlib.sha256(plan.read_bytes()).hexdigest(),
                     hashlib.sha256(cal.read_bytes()).hexdigest())
        for i in (84, 85):
            rows = [dict(Code=b.code, Date=b.date, O=b.o, H=b.h, L=b.l, C=b.c,
                         Vo=b.volume, Va=b.value, AdjFactor=1, AdjC=1)
                    for series in f.series.values() for b in series[i:i+1]]
            self.write(i, rows)
        self.rows = rows

    def write(self, i, rows):
        day = self.f.days[i]
        (self.folder / (day + ".json")).write_text(json.dumps({"date": day, "rows": rows}),
                                                   encoding="utf-8")

    def check(self, index=85):
        f = self.f

        def files():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in f.root.rglob("*") if p.is_file()}

        before = files()
        with patch("swing.forward.compare") as score, patch("trial_feed.fetch") as fetch:
            result = compare(*self.args, f.days[index], f.at(85))
            fetch.assert_not_called()
            score.assert_not_called()
        self.assertEqual(files(), before)
        return result

    def add_session(self):
        f = self.f
        f.write(f.chart, f.rows(84, 85))
        intake(f.root, f.cal, f.at(85), f.chart)

    def test_missing_then_match(self):
        self.assertEqual(self.check(84)["status"], "matched")
        self.assertEqual(self.check()["missing"], [{"source": "rss", "date": self.f.days[85]}])
        self.add_session()
        result = self.check()
        self.assertEqual((result["status"], result["matched"], result["expected"]), ("matched", 6, 6))
        (self.folder / (self.f.days[84] + ".json")).unlink()
        self.assertEqual(self.check()["status"], "missing")

    def test_report_field_and_missing_symbol(self):
        self.add_session()
        self.write(85, self.rows[1:])
        self.assertEqual(self.check()["missing"][0]["code"], self.rows[0]["Code"])
        self.rows[0]["H"] *= 2
        self.rows[1]["Vo"] *= 1000
        self.rows[1]["Va"] *= 1000
        self.write(85, self.rows)
        result = self.check()
        self.assertEqual(result["status"], "review")
        self.assertEqual([x["fields"] for x in result["differences"]], [["H"], ["Vo"]])

    def test_invalid_inputs(self):
        self.add_session()
        with self.assertRaises(ValueError):
            self.check(86)
        for bad in (self.rows * 2, [dict(self.rows[0], Date=self.f.days[84])] + self.rows[1:]):
            self.write(85, bad)
            with self.assertRaises(ValueError):
                self.check()
        self.write(85, self.rows)
        (self.f.root / "calendar.json").write_text("[]", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.check()
