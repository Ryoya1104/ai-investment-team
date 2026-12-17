from dataclasses import replace
from datetime import date, timedelta
import unittest

import team_reply_context as context
from tests.test_team_prices import bar


def fixture(prices, volume, factor=1):
    start = date(2026, 1, 1)
    sequence = [200]*70 + [100]*(30-len(prices)) + prices
    bars = []
    for i, x in enumerate(sequence):
        b = bar((start+timedelta(days=i)).isoformat(), "12340", x, x, factor if i == 99 else 1)
        bars.append(replace(b, volume=volume if i == 99 else 100))
    signs = context.source.team_issue_path.signals(bars, 99, {"trend", "breakout"})
    return bars, dict(signs=signs)


def run(bars, case):
    return context.measures(bars, "12340", bars[-1].date, case)


class ContextTests(unittest.TestCase):
    def test_higher_volume_on_falling_day(self):
        bars, case = fixture([101, 99], 300)
        record = run(bars, case)
        self.assertEqual(record["relative"], "3.00")
        self.assertEqual(record["move"], -1)
        self.assertEqual(record["window"]["ratio"], "0.90")
        self.assertEqual(record["other19"]["ratio"], "1.00")
        self.assertEqual((record["window"]["up"], record["window"]["other"], record["flat"]), (1, 19, 18))
        self.assertEqual(record["window"]["mean_other"], 2100/19)

    def test_unchanged_split_and_rounding(self):
        bars, case = fixture([102, 51], 201, 0.5)
        record = run(bars, case)
        self.assertEqual(record["move"], 0)
        self.assertEqual(record["flat"], 19)
        self.assertEqual(record["prior_mean"], 200)
        self.assertEqual(record["relative"], "1.00")
        self.assertEqual(case["signs"]["B2"], 0)

    def test_only_rise_on_last_day(self):
        bars, case = fixture([110], 200)
        record = run(bars, case)
        self.assertEqual(record["window"]["ratio"], "2.00")
        self.assertIsNone(record["other19"]["ratio"])
        self.assertEqual(record["slope"], "0.40")
        self.assertEqual(record["revised"], "0.00")
        self.assertTrue(record["would_lose"])
        bars, case = fixture([100], 200)
        self.assertIsNone(run(bars, case)["window"]["ratio"])

    def test_hypothetical_changes_only_last_close(self):
        bars, case = fixture([95, 70]+[100]*23+[102], 100)
        rec = run(bars, case)
        self.assertAlmostEqual(rec["substitute"], 98.8)
        self.assertAlmostEqual(rec["old"], 98.6)
        self.assertFalse(rec["would_lose"])
        self.assertNotEqual(rec["substitute"], sum(x.c for x in bars[-26:-1])/25)
        with self.assertRaises(ValueError):
            run(bars[::-1], case)
        with self.assertRaises(ValueError):
            run(bars, dict(signs=dict(case["signs"], T3=-1)))

    def test_selected_and_eligible_are_separate(self):
        bars, case = fixture([101, 99], 300)
        sample = dict(cases={"S01": case}, team={"S01": dict(強気="F1")})
        sample["cases"]["S01"]["signs"]["F1"] = 1
        item = dict(left="T5", right="B2", stage="initial", label="S01")
        proof = dict(companies={"S01": dict(code="12340")}, items=[item])
        args = bars[-1].date, sample, proof, {"12340": bars}
        data = context.inspect_day(*args)
        counts = context.counts({"d": data})
        self.assertEqual(counts["eligible"]["volume"], 1)
        self.assertEqual(counts["initial"]["fall"], 1)
        self.assertEqual(counts["dialogue"], {})
        proof["items"].append(item)
        with self.assertRaises(ValueError):
            context.inspect_day(*args)
