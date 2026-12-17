from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import replace
from io import StringIO
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_claim_numbers as study
from tests.test_team_forward import trial, market_days, clock
from tests.test_team_hypotheses import history
from tests.test_team_prices import bar


def data():
    base = trial()
    for label, key in (("S01", "B1"), ("S02", "F2")):
        base["rows"][label]["claim"] = key
    reg = study.forward.registration(base, market_days(), clock().isoformat())
    d = reg["date"]
    days = reg["scheduled"]
    prior = history([100]*99+[120])
    prior[-1] = replace(prior[-1], date=d)
    original = {"12340": prior}
    market = {"12340": prior+[bar(day, "12340", 110, c)
                              for day, c in zip(days, [120, 100, 106, 115, 120])]}
    for code in ("56780", "13060"):
        market[code] = [bar(t, code, 100, 102) for t in [d, *days[:5]]]
    marks = {1: {k: rows[:-4] for k, rows in market.items()}, 5: market}
    timeline = {n: study.prices.measure(reg, n, v) for n, v in marks.items()}
    timeline[20] = dict(last=days[19], status="not_due")
    return reg, original, timeline, marks


class ClaimNumberTests(unittest.TestCase):
    def test_open_and_end(self):
        reg, original, timeline, markets = data()
        result = study.audit(reg, original, timeline, markets)
        start = result["initial"]["S01"]
        origin = start["origin"]
        self.assertEqual((origin["left"], origin["right"]), ("120.0", "100.0"))
        end = result["horizons"]["5"]
        self.assertEqual(end["companies"]["S02"]["summary"]["status"], "needs_filing")
        row = end["companies"]["S01"]
        self.assertEqual(row["summary"]["status"], "recovered")
        self.assertEqual(row["summary"]["first"], reg["scheduled"][1])
        self.assertEqual([v["sign"] for v in row["rows"]], [1, 0, 1, 1, 1])
        self.assertAlmostEqual(row["move"]["pct"], 100*(120/110-1))
        self.assertAlmostEqual(row["difference"], row["move"]["pct"]-2)
        self.assertNotIn("companies", result["horizons"]["20"])
        self.assertEqual(study.origin_value(None, "56780", "留保", reg["date"])["status"], "no_claim")

    def test_price_units_and_trend(self):
        prices = history([100]*99+[120, 120, 55])
        for key in study.TITLES:
            orig = study.origin_value(prices[:100], "12340", key, prices[99].date)
            end = study.daily_values(prices, "12340", key, prices[99].date, [p.date for p in prices[100:]], orig)
            self.assertEqual([v["sign"] for v in end["rows"]], [1, -1])
            self.assertIn("%" if key in ("T3", "T4") else "円", study.sentence(key, orig))
        prices[99] = replace(prices[99], c=100.001)
        with self.assertRaises(ValueError):
            study.origin_value(prices[:100], "12340", "T1", prices[99].date)

    def test_corporate_action(self):
        bars = history([100]*99+[120, 60, 32])
        bars[-2] = replace(bars[-2], factor=.5, o=60, exrt="1")
        bars[-1] = replace(bars[-1], factor=.5, exrt="1")
        orig = study.origin_value(bars[:100], "12340", "B1", bars[99].date)
        later = [b.date for b in bars[100:]]
        check = study.daily_values(bars, "12340", "B1", bars[99].date, later, orig)
        self.assertEqual([v["right"] for v in check["rows"]], ["50.0", "25.0"])
        pct = study.prices.change(bars, "12340", bars[99].date, later)
        result = study.movement(bars, "12340", bars[99].date, later, pct)
        self.assertEqual(float(result["adjusted"]), 30.)
        self.assertAlmostEqual(result["pct"], 100*(32/30-1))
        with self.assertRaises(ValueError):
            study.movement(bars, "12340", bars[99].date, later, pct+1)

    def test_missing_and_drift(self):
        reg, original, timeline, markets = data()
        markets[1]["12340"] = None
        timeline[1] = study.prices.measure(reg, 1, markets[1])
        partial = study.audit(reg, original, timeline, markets)["horizons"]["1"]
        self.assertEqual(partial["companies"]["S01"]["summary"]["status"], "missing")
        self.assertIsNone(partial["companies"]["S01"]["move"])
        timeline[1]["benchmark_pct"] += 1
        with self.assertRaises(ValueError):
            study.audit(reg, original, timeline, markets)
        reg, original, timeline, markets = data()
        changed = deepcopy(markets[5])
        changed["12340"][-5] = replace(changed["12340"][-5], c=111)
        markets[5] = changed
        with self.assertRaises(ValueError):
            study.audit(reg, original, timeline, markets)
        with self.assertRaises(ValueError):
            study.audit(reg, original, timeline, {**markets, 20: changed})

    def test_replay(self):
        reg, original, timeline, markets = data()
        def replay(root, ledger, day, when, observe):
            for n in markets:
                observe(reg, n, markets[n])
            return reg, timeline
        with (patch.object(study, "root_dir", return_value=None),
              patch.object(study.forward, "ledger_path", return_value=None),
              patch.object(study.forward, "initial", return_value=reg["initial"]) as initial,
              patch.object(study.prices, "evaluate", side_effect=replay),
              patch.object(study, "original_market", return_value=original), redirect_stdout(StringIO()) as out):
            self.assertEqual(study.main(["--input", "day", "--folder", "trial"]), 0)
            self.assertIn("当初の直前60日高値", out.getvalue())
            initial.return_value = dict(reg["initial"], plan=digest("altered"))
            with self.assertRaises(ValueError):
                study.evaluate(None, None, None, None, clock)
