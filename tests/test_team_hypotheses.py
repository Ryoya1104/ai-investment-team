import unittest
from datetime import date, timedelta
from dataclasses import replace

import team_hypotheses as checks
import team_price_view as view
from tests.test_team_prices import bar


def history(closes):
    start = date(2024, 1, 1)
    return [bar((start + timedelta(days=i)).isoformat(), "12340", c, c) for i, c in enumerate(closes)]


def follow(series, key, start=99):
    return checks.trace(series, "12340", key, series[start].date, [b.date for b in series[start+1:]])


class HypothesisTest(unittest.TestCase):
    def test_original_high_touch_and_recovery(self):
        series = history([100]*99 + [120, 119, 100, 108])
        self.assertEqual(follow(series[:101], "B1")["status"], "maintained")
        self.assertEqual(follow(series[:102], "B1")["status"], "review")
        end = follow(series, "B1")
        self.assertEqual(end, dict(status="recovered", first=series[101].date, last=series[102].date))
        self.assertIn("回復", view.hypothesis_result(end))
        self.assertIn(series[101].date, view.hypothesis_result(end))

    def test_splits_only_after_they_happen(self):
        series = history([100]*99 + [120, 101, 54, 50])
        series[101] = replace(series[101], factor=0.5, exrt="1")
        self.assertEqual(follow(series[:-1], "B1")["status"], "maintained")
        self.assertEqual(follow(series, "B1")["first"], series[-1].date)
        series[100] = replace(series[100], c=99)
        self.assertEqual(follow(series, "B1")["first"], series[100].date)

    def test_trend_and_original_rounded_strength(self):
        series = history([100]*99 + [120, 121, 70])
        self.assertEqual(follow(series, "T1")["status"], "review")
        self.assertEqual(follow(series, "T2")["status"], "maintained")
        series = history([100]*99 + [120, 121, 55])
        for key in ("T1", "T2", "T3", "T4"):
            self.assertEqual(follow(series[:-1], key)["status"], "maintained")
            self.assertEqual(follow(series, key)["first"], series[-1].date)
        flat = history([100]*99 + [100.001, 102])
        for key in ("T1", "T2", "T3", "T4", "B1"):
            with self.assertRaises(ValueError):
                follow(flat, key)

    def test_missing_period_wrong_evidence_and_abstention(self):
        series = history([100]*99 + [120, 115, 110])
        with self.assertRaises(ValueError):
            checks.trace(series, "12340", "B1", series[99].date, [series[-1].date])
        with self.assertRaises(ValueError):
            checks.trace(series, "12340", "B1", series[99].date, [series[100].date])
        with self.assertRaises(ValueError):
            follow(series, "T5")
        series[-1] = replace(series[-1], code="99990")
        with self.assertRaises(ValueError):
            follow(series, "B1")
        for claim, status in (("T3", "missing"), ("留保", "no_claim"), ("F2", "needs_filing")):
            self.assertEqual(checks.trace(None, "12340", claim, "day", [])["status"], status)

    def test_same_day_as_price_comparison(self):
        series = history([100]*99 + [120, 99])
        day = series[-1].date
        rows = dict(S01=dict(claim="B1", code="12340"))
        reg = dict(date=series[99].date, initial=dict(rows=rows), scheduled=[day])
        report = checks.inspect(reg, 1, {"12340": series})
        self.assertEqual(report["S01"]["first"], day)
        text = view.hypotheses(reg["initial"], {"S01": dict(name="<sample>")}, {1: report})
        self.assertIn("&lt;sample&gt;", text)
        self.assertIn("今回突破した高値", text)
        self.assertIn("見直し条件に該当", text)
