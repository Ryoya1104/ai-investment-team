import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import earnings_study as study
from forecast_revision import classify, compare, fiscal_end, lock, run
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.synthetic import business_dates
from tests.test_earnings_audit import event


class ForecastTest(unittest.TestCase):
    def setUp(self):
        self.a = dict(code="1111", release="2026-08-05", source="https://example.org/q1",
                      fiscal_end="2027-03-31", section="1", metric="operating_profit", million=20)
        self.prior = dict(self.a, release="2026-05-01", source="https://example.org/annual", million=15)
        self.b = dict(self.a, release="2026-11-05", source="https://example.org/q2", million=10)
        self.events = [dict(self.a, previous=self.prior), dict(self.b, previous=self.a)]
        first = dict(code=self.a["code"], release=self.a["release"], source=self.a["source"],
                     period_end="2026-06-30", months=3, reason="test", section="p1",
                     sales=110, prior_sales=100, op=10, prior_op=5, view="keep")
        second = dict(first, release=self.b["release"], source=self.b["source"],
                      period_end="2026-09-30", months=6)
        self.batch = dict(reviewed="2026-12-15", reviewer="test", events=[first, second])
        self.original = dict(fingerprint="id", batch=self.batch)

    def classify(self, rows):
        return classify(self.original, dict(fingerprint="id", events=rows))

    def test_direction_is_inferred_and_independent_of_input_order(self):
        self.assertEqual(self.classify(self.events), self.classify(self.events[::-1]))
        for before, after, label in ((-10, -5, "up"), (-10, 3, "up"), (5, 5, "flat"), (6, -2, "down")):
            first = dict(self.a, previous=dict(self.prior, million=before), million=after)
            second = dict(self.b, previous=dict(self.a, million=after))
            self.assertEqual(self.classify([first, second])["1111", "2026-08-05"], label)

    def test_month_end_and_fiscal_rollover(self):
        for end, months, expected in (("2027-11-30", 9, "2028-02-29"), ("2026-03-31", 12, "2027-03-31"),
                                      ("2026-06-30", 6, "2026-12-31")):
            self.assertEqual(fiscal_end(dict(period_end=end, months=months)), expected)
        with self.assertRaises(ValueError):
            fiscal_end(dict(period_end="2026-06-24", months=3))

    def test_no_lookahead_and_consistent_evidence(self):
        a, b = self.events
        for wrong in (dict(self.a, release=b["release"]), dict(self.a, release="2027-01-01"),
                      dict(self.a, million=False), dict(self.a, million=21), dict(self.a, code="2222"),
                      dict(self.a, source="https://example.org/other"), dict(self.a, fiscal_end="2028-03-31"),
                      dict(self.a, metric="ebitda"), dict(self.a, source="file:///test"),
                      self.prior, None):
            with self.subTest(previous=wrong), self.assertRaises(ValueError):
                self.classify([a, dict(b, previous=wrong)])
        for rows in ([a], [a, a], [a, dict(b, source=a["source"])], [a, dict(b, fiscal_end="2026-12-31")],
                     [a, dict(b, million=True)], [a, dict(b, million=0.5)], [a, dict(b, metric="ebitda")]):
            with self.assertRaises(ValueError):
                self.classify(rows)
        with self.assertRaises(ValueError):
            classify(self.original, dict(fingerprint="wrong", events=self.events))

    def test_incomparable_does_not_become_flat(self):
        for metric in ("ebitda", "adjusted_profit", "qualitative", "unverified"):
            rows = [dict(row, million=None, previous=None, metric=metric) for row in self.events]
            self.assertEqual(set(self.classify(rows).values()), {"unavailable"})

    def test_distinct_routes_use_same_comparable_denominator(self):
        days = business_dates("2026-01-05", 40)
        market = {code: [Bar(d, code, 990, 1000, 980, 990, 100000, 99000000,
                             990, 1000, 980, 990, 100000) for d in days]
                  for code in (BENCHMARK_CODE, "11110", "22220")}
        rows = [event("1111", days[12], -0.2, False),
                dict(event("2222", days[14], 0.1, False), numeric=False),
                event("2222", days[18], 0.9, False)]
        for row, ref in zip(rows, (0.02, 0.04, 0.12)):
            for h in ("5", "20"):
                row[h]["etf"] = ref
        report = dict(date=days[-1], rows=rows)
        original = copy.deepcopy(report)
        mapping = {("1111", days[12]): "flat", ("2222", days[14]): "up", ("2222", days[18]): "unavailable"}
        result = compare(report, market, mapping)
        self.assertEqual(result["selected"], {"growth": 1, "upward": 1, "both": 0})
        self.assertEqual(result["comparable"], 2)
        self.assertAlmostEqual(result["returns"]["20"]["etf"], 0.03)
        self.assertAlmostEqual(result["returns"]["20"]["up_minus_growth"], 0.15)
        self.assertIsNone(result["accounts"]["low_first"]["both"]["net_yen"])
        self.assertEqual(report, original)
        self.assertFalse(compare(report, {}, dict.fromkeys(mapping, "unavailable"))["returns"])
        mapping["2222", days[14]] = "down"
        self.assertIsNone(compare(report, market, mapping)["accounts"]["high_first"]["up_minus_growth_yen"])

    def test_saved_once_and_tamper_detected_before_replay(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            inputs = study.read(study.lock(out, self.batch))
            extra = dict(fingerprint=inputs["fingerprint"], events=self.events)
            path = lock(out, extra)
            self.assertEqual(path, lock(out, extra))
            changed = [self.events[0], dict(self.events[1], million=500)]
            with self.assertRaises(ValueError):
                lock(out, dict(extra, events=changed))
            saved = study.read(path)
            saved["forecasts"]["events"] = changed
            path.write_text(json.dumps(saved), encoding="utf-8")
            with patch("earnings_audit.replay") as replay, self.assertRaises(ValueError):
                run(out, out)
            replay.assert_not_called()
