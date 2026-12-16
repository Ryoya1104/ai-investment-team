from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_screen_timing as timing
from tests.test_team_screen_draw import inputs
from tests.test_team_screen_prices import make


class TestTiming(unittest.TestCase):
    def test_interval_splits_at_candidate_entry_and_after(self):
        code = "10000"
        dates = [f"2025-10-{i:02}" for i in range(1, 8)]
        prices = [100, 55, 33, 33, 18, 18, 18]
        ratios = [1, 0.5, 0.5, 1, 0.5, 1, 1]
        bars = [make(d, code, price=p, factor=f) for d, p, f in zip(dates, prices, ratios)]
        bars[2] = replace(bars[2], o=30)
        def check():
            return timing.interval(bars, dates, code, 20)
        r = check()
        self.assertAlmostEqual(r["signal"], 10)
        self.assertAlmostEqual(r["overnight"], (30/27.5-1)*100)
        self.assertAlmostEqual(r["first"], 10)
        self.assertAlmostEqual(r["rest"], (18/16.5-1)*100)
        self.assertAlmostEqual(r["forward"], 20)
        bars[-1] = replace(bars[-1], c=19)
        with self.assertRaisesRegex(ValueError, "5営業日"):
            check()
        bars[1] = None
        with self.assertRaisesRegex(ValueError, "不正"):
            check()

    def test_same_date_only_and_equal_weights(self):
        def row(k, value):
            return dict(kind=k, **dict.fromkeys(timing.PERIODS, value))
        rows = dict(a={"1": row("breakout", 5), "2": row("both", 3), "3": row("trend", 1)},
                    b={"1": row("breakout", 0), "2": row("trend", 1)},
                    c={"1": row("trend", 9)}, d={"1": row("breakout", 10)})
        r = timing.matched(rows, list(rows), timing.SETS["any_high"])
        self.assertEqual((r["days"], r["dates"], r["high"], r["trend"]), (2, ["a", "b"], 3, 2))
        self.assertEqual(r["first"]["difference"], dict(mean=1, median=1, below=1, leave_one_out=[-1, 3]))
        self.assertEqual(timing.matched(rows, ["a", "b"], ("both",))["forward"]["difference"]["mean"], 2)
        self.assertEqual(timing.matched(rows, ["b"], ("both",)), {"days": 0})

    def test_record_and_replay(self):
        fixed, actual, dates = inputs()
        draws = timing.draw.collect(fixed, actual)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = dict(date=dates[-1])
            spec = dict(calendar=["2025-03-31", *dates])
            raw = {d: d for d in spec["calendar"]}
            codes = fixed["rows"][dates[0]]["new"]
            def quotes(root, d, check):
                self.assertEqual(d, check)
                bars = {k: make(d, k, 120 if i == 5 else 110) for i, k in enumerate(codes)}
                return bars, codes, bars
            timing.save_once(folder / "screen-draw", dates[-1], draws, indent=2)
            with patch.object(timing.screen, "inputs", return_value=(folder, spec, source, raw)), \
                    patch.object(timing.prices, "paired", return_value=(fixed, actual)), \
                    patch.object(timing.history, "one_day", side_effect=quotes), \
                    patch.object(timing.light_day, "checked_bar", side_effect=lambda v: v):
                args = ["--folder", tmp, "--from-month", dates[0], "--as-of", dates[-1]]
                self.assertEqual(timing.main([*args, "--save"]), 0)
                saved = timing.evaluate(None)
                self.assertEqual(len(saved["rows"]), 2)
                self.assertEqual(saved["source"], digest(draws))
                self.assertEqual(saved["summary"]["full"]["any_high"]["days"], 0)
                spec["calendar"].pop(0)
                with self.assertRaisesRegex(ValueError, "日足"):
                    timing.evaluate(None)
