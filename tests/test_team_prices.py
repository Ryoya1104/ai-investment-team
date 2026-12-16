import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from swing.bars import Bar
from swing.record_store import save_once
from tests.test_team_forward import clock, market_days, trial
import team_forward
import team_prices as prices


def bar(day, code, opening, closing, factor=1):
    high, low = max(opening, closing), min(opening, closing)
    return Bar(day, code, opening, high, low, closing, 100, 100 * opening,
               opening, high, low, closing, 100, factor, "1" if factor != 1 else None)


class PriceTest(unittest.TestCase):
    def setUp(self):
        self.reg = team_forward.registration(trial(), market_days(), clock().isoformat())
        self.day = self.reg["date"]
        self.days = self.reg["scheduled"]

    def market(self, n):
        return {code: [bar(self.day, code, 60, 79)]
                + [bar(d, code, 100, final) for d in self.days[:n]]
                for code, final in (("12340", 105), ("56780", 97), ("13060", 102))}

    def test_open_price_and_skips(self):
        for n in (1, 5, 20):
            stats = prices.measure(self.reg, n, self.market(n))
            self.assertAlmostEqual(stats["companies"]["S01"]["pct"], 5)
            self.assertAlmostEqual(stats["companies"]["S02"]["difference_pp"], -5)
            self.assertAlmostEqual(stats["groups"]["all"]["difference_pp"], -1)
            self.assertAlmostEqual(stats["groups"]["screen"]["pct"], 5)
            self.assertEqual(stats["groups"]["lead"]["status"], "no_selection")
            self.assertNotIn("pct", stats["groups"]["lead"])
            self.assertEqual(stats["groups"]["lead_追跡"]["members"], ["S01", "S02"])
            self.assertEqual(stats["last"], self.days[n-1])

    def test_adjustment_at_start_and_later_split(self):
        first = self.market(1)
        first["12340"][1] = bar(self.days[0], "12340", 100, 105, 0.5)
        self.assertAlmostEqual(prices.measure(self.reg, 1, first)["companies"]["S01"]["pct"], 5)
        later = self.market(5)
        later["12340"][-1] = bar(self.days[4], "12340", 50, 52.5, 0.5)
        self.assertAlmostEqual(prices.measure(self.reg, 5, later)["companies"]["S01"]["pct"], 5)

    def test_missing_and_mislabeled(self):
        market = self.market(5)
        del market["56780"]
        partial = prices.measure(self.reg, 5, market)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["groups"]["all"]["absent"], ["S02"])
        self.assertNotIn("pct", partial["groups"]["all"])
        self.assertEqual(partial["groups"]["single"]["status"], "measured")
        for change in (dict(date=self.day), dict(code="56780"), dict(factor=float("nan"))):
            wrong = self.market(5)
            wrong["12340"][1] = replace(wrong["12340"][1], **change)
            with self.assertRaises(ValueError):
                prices.measure(self.reg, 5, wrong)
        for bad in (self.market(4), self.market(6), {}):
            with self.assertRaises(ValueError):
                prices.measure(self.reg, 5, bad)

    def test_does_not_advance_missing_day(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ledger = root / "registered"
            save_once(ledger, self.day, self.reg, indent=2)
            (root / "audit").mkdir()
            (root / "audit" / (self.days[0] + ".json")).touch()
            with patch("team_prices.verify_original"), patch("light_study.inputs", return_value=({}, {}, "sha")), \
                    patch("light_study.market", return_value=(self.market(1), {})) as fetch:
                _, pending = prices.evaluate(root, ledger, self.day, clock, save=True)
                self.assertFalse(fetch.called)
                self.assertEqual(pending[1]["status"], "not_due")
                self.assertFalse((root / "outcomes").exists())

                def now():
                    return datetime.fromisoformat(self.days[4] + "T17:00:00+09:00")

                _, result = prices.evaluate(root, ledger, self.day, now, save=True)
                self.assertEqual(result[1]["status"], "measured")
                self.assertEqual(result[5]["status"], "awaiting_data")
                self.assertEqual(result[20]["status"], "not_due")
                self.assertEqual(prices.evaluate(root, ledger, self.day, now)[1], result)
                path = root / "outcomes" / "1" / (self.day + ".json")
                path.write_text("{}", encoding="utf-8")
                with self.assertRaises(ValueError):
                    prices.evaluate(root, ledger, self.day, now)
