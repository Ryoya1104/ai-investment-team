from collections import Counter
from fractions import Fraction
from itertools import permutations
from pathlib import Path
import random
from statistics import fmean, pvariance
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.daily import VIEWPOINT_ORDER
from swing.forward import digest
from swing.select import cap_by_viewpoint, day_seed
import team_screen_draw as draw
from tests.test_team_screen_prices import sample


def inputs():
    fixed, source, original, quotes, dates, codes = sample()
    for day, row in fixed["rows"].items():
        if day == dates[1]:
            row["new"] = row["new"][:4]
        chosen, _ = cap_by_viewpoint(day, row["new"], row["active"].__getitem__, 5, VIEWPOINT_ORDER)
        random.Random(day_seed(day, "autovest-labels")).shuffle(chosen)
        row["shown"] = chosen
        if day in source["packets"]:
            source["packets"][day]["rows"] = source["packets"][day]["rows"].copy()
            for k, code in zip(source["packets"][day]["rows"], chosen, strict=True):
                source["packets"][day]["rows"][k] = dict(code=code)
                if day == dates[0]:
                    original["horizons"]["5"]["daily"][day]["companies"][k] = (
                        quotes[dates[5]][code].c/100-1)*100
    quotes[dates[8]].pop(codes[2])
    fixed["source"] = original["source"] = digest(source)
    report = draw.prices.collect(fixed, source, original, quotes.__getitem__)
    return fixed, report, dates


class TestDraw(unittest.TestCase):
    def test_all_permutations_of_original_selection(self):
        class Shuffle:
            def shuffle(self, order):
                order[:] = perm

        for a, b, c in ((3, 2, 1), (4, 1, 2), (1, 4, 1), (0, 0, 6),
                        (6, 0, 0), (4, 2, 0), (4, 0, 2), (2, 0, 4)):
            n = a+b+c
            types = [0]*a+[1]*b+[2]*c
            views = [["trend"], ["breakout"], ["trend", "breakout"]]
            rows, outcomes = Counter(), []
            prices = [i*i-7 for i in range(n)]
            with patch("swing.select.random.Random", new=lambda seed: Shuffle()):
                for perm in permutations(range(n)):
                    chosen, _ = cap_by_viewpoint("day", range(n), lambda i: views[types[i]], 5, VIEWPOINT_ORDER)
                    rows[tuple(sum(types[i] == k for i in chosen) for k in range(3))] += 1
                    outcomes.append(fmean(prices[k] for k in chosen))
            counts = {k: Fraction(v, len(outcomes)) for k, v in rows.items()}
            self.assertEqual(draw.distribution(a, b, c), counts)
            m = draw.moments([prices[:a], prices[a:a+b], prices[a+b:]])
            self.assertAlmostEqual(m["expected"], fmean(outcomes))
            self.assertAlmostEqual(m["within"]+m["composition"], pvariance(outcomes))
            self.assertAlmostEqual(sum(m["slots"].values()), 5)
        self.assertEqual(draw.distribution(0, 1, 2), {(0, 1, 2): 1})

    def test_all_dates_and_exclusions(self):
        fixed, report, dates = inputs()
        data = draw.collect(fixed, report)
        full = data["summary"]["full"]
        self.assertEqual(full["days"], 2)
        self.assertEqual(full["excluded"], dict(pending=5, no_draw=1, missing=5))
        self.assertEqual(data["summary"]["first"]["days"], 1)
        self.assertEqual(data["summary"]["other"]["days"], 1)
        self.assertEqual(sum(data["summary"][f"phase{i}"]["days"] for i in range(5)), 2)
        self.assertAlmostEqual(full["means"]["allocation"], 0)
        self.assertAlmostEqual(full["means"]["order"], full["means"]["difference"])
        self.assertGreater(full["shuffle_sd"], 0)
        self.assertNotIn("means", data["summary"]["phase4"])
        with TemporaryDirectory() as tmp, patch.object(draw.prices, "validated", return_value=(Path(tmp), fixed, report)):
            args = ["--from-month", dates[0], "--as-of", dates[-1], "--folder", tmp]
            self.assertEqual(draw.main([*args, "--save"]), 0)
            self.assertEqual(draw.main(args), 0)

    def test_changes_fail_closed(self):
        fixed, report, dates = inputs()
        row = fixed["rows"][dates[0]]
        row["shown"].reverse()
        report["screen"] = digest(fixed)
        with self.assertRaisesRegex(ValueError, "当初"):
            draw.collect(fixed, report)
        row["shown"].reverse()
        report["screen"] = digest(fixed)
        report["rows"][dates[0]]["candidates"].pop(row["new"][0])
        with self.assertRaisesRegex(ValueError, "価格"):
            draw.collect(fixed, report)
