import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from earnings_study import lock, run, score
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.synthetic import business_dates


class EarningsTest(unittest.TestCase):
    def setUp(self):
        self.days = business_dates("2026-04-01", 25)
        self.market = {}
        for code in ("11110", "22220", BENCHMARK_CODE):
            self.market[code] = [Bar(d, code, 100, 120, 80, 100, 100, 10000,
                                     100, 120, 80, 100, 100) for d in self.days]
        event = dict(code="1111", release=self.days[1], period_end="2026-03-31", months=12,
                     sales=110, prior_sales=100, op=10, prior_op=5, view="keep",
                     reason="fixture", source="https://example.org/ir", section="1")
        self.batch = dict(reviewer="fixture", reviewed=self.days[-1],
                          events=[event, dict(event, code="2222", view="avoid")])

    def test_equal_slots_and_next_open(self):
        for c, v in (("11110", 110), ("22220", 90)):
            self.market[c][21] = replace(self.market[c][21], ac=v)
        result = score(self.batch, self.market)
        self.assertEqual(result["rows"][0]["entry"], self.days[2])
        self.assertEqual(result["rows"][1]["5"]["exit"], self.days[6])
        self.assertAlmostEqual(result["results"]["20"]["numeric"], -0.001)
        self.assertAlmostEqual(result["results"]["20"]["text"], (0.10 - 0.00105) / 2)
        self.assertAlmostEqual(result["results"]["20"]["delta"], (0.10 + 0.00095) / 2)
        for i in (1, 22):
            self.market["11110"][i] = replace(self.market["11110"][i], ac=120)
        self.assertEqual(score(self.batch, self.market), result)

    def test_no_promotions_or_silent_drop(self):
        self.batch["events"][0].update(op=-1, prior_op=-10)
        self.batch["events"][1].update(view="uncertain", prior_op=-5)
        report = score(self.batch, self.market)
        self.assertEqual((report["qualified"], report["kept"], report["uncertain"]), (1, 0, 1))
        self.assertEqual(report["results"]["5"]["text"], 0)
        self.batch["events"][1]["sales"] = 90
        self.assertEqual(score(self.batch, self.market)["results"], {})

    def test_missing_or_misaligned(self):
        for code in self.market:
            with self.assertRaises(ValueError):
                score(self.batch, dict(self.market, **{code: self.market[code][:5] + self.market[code][6:]}))
        with self.assertRaises(ValueError):
            score(dict(self.batch, reviewed=self.days[20]), self.market)

    def test_bad_evidence_or_duplicates(self):
        a, b = self.batch["events"]
        for changed in (a, dict(b, sales=float("nan")), dict(b, view=""), dict(b, source=""),
                        dict(b, reason=" "), dict(b, release="2027-01-01"), dict(b, period_end="2026-06-30")):
            with self.assertRaises(ValueError):
                score(dict(self.batch, events=[a, changed]), self.market)

    def test_locked_judgments(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            p = lock(out, self.batch)
            self.assertEqual(p, lock(out, self.batch))
            self.batch["events"][0]["view"] = "avoid"
            with self.assertRaises(ValueError):
                lock(out, self.batch)
            blob = json.loads(p.read_text(encoding="utf-8"))
            blob["batch"] = self.batch
            p.write_text(json.dumps(blob), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "固定時"):
                run(out, out)
