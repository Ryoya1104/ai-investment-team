from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.bars import Bar
from swing.forward import digest
import team_screen_prices as prices


def make(d, code, price=110, factor=1):
    return Bar(d, code, 100, max(100, price), min(100, price), price, 500, 50000,
               100, max(100, price), min(100, price), price, 500, factor)


def sample():
    dates = [f"2025-04-{i:02}" for i in range(1, 14)]
    codes = [f"{1000+i}0" for i in range(8)]
    groups = dict(continuous=codes, eligible=codes[:7], active={c: ["trend"] for c in codes[:7]},
                  new=codes[:6], shown=codes[:5])
    quotes = {d: {c: make(d, c, 100 if c == prices.ETF else 120 if c == codes[5] else 110)
                  for c in [*codes, prices.ETF]} for d in dates}
    shown = {f"S{i:02}": dict(code=c) for i, c in enumerate(codes[:5], 1)}
    packets = {dates[0]: dict(rows=shown), dates[-1]: dict(rows=shown)}
    source = dict(date=dates[-1], packets=packets, calendar=[""]*99+dates)
    screened = dict(date=dates[-1], source=digest(source), stage_names=list(prices.STAGES),
                    horizon=5, rows={d: deepcopy(groups) for d in dates})
    row = dict(date=dates[0], first=dates[1], last=dates[5], benchmark_pct=0.0,
               companies={k: (110/100-1)*100 for k in shown})
    scores = dict(date=dates[-1], source=digest(source),
                  horizons={"5": dict(daily={dates[0]: row}, not_due={dates[-1]: 0})})
    return screened, source, scores, quotes, dates, codes


class TestPrices(unittest.TestCase):
    def test_calendar_phases_and_first_day(self):
        fixed, src, scores, quotes, days, codes = sample()
        result = prices.collect(fixed, src, scores, quotes.__getitem__)
        self.assertEqual(list(result["pending"]), days[-5:])
        roll = result["summary"]
        self.assertEqual(sum(roll["phase"+str(i)]["common"]["days"] for i in range(5)), 8)
        self.assertEqual(roll["first"]["common"]["days"], 1)
        self.assertEqual(roll["other"]["common"]["days"], 7)
        self.assertEqual(roll["full"]["drawings"]["days"], 8)
        self.assertAlmostEqual(roll["full"]["drawings"]["steps"]["shown"]["mean"], -10)
        self.assertAlmostEqual(roll["full"]["common"]["steps"]["shown"]["mean"], -10/6)
        self.assertAlmostEqual(roll["full"]["common"]["gap"], 10)
        self.assertEqual(roll["full"]["groups"]["breakout"]["study"]["days"], 0)
        self.assertEqual(roll["full"]["groups"]["ongoing"]["counts"]["priced"], 8)
        first = result["rows"][days[0]]
        self.assertEqual(first["first"], days[1])
        quotes[days[6]].pop(codes[1])
        new = prices.collect(fixed, src, scores, quotes.__getitem__)
        self.assertEqual(first, new["rows"][days[0]])
        self.assertEqual(new["summary"]["full"]["common"]["days"], 8)
        self.assertEqual(new["summary"]["full"]["complete"]["days"], 2)
        self.assertEqual(new["summary"]["full"]["groups"]["new"]["counts"]["missing"], 6)
        self.assertEqual(new["summary"]["full"]["drawings"]["days"], 2)
        self.assertEqual(new["rows"][days[1]]["absent"], [codes[1]])

    def test_split_at_open_late_split_and_no_trade(self):
        fixed, _, _, quotes, days, codes = sample()
        code = codes[1]
        quotes[days[1]][code] = make(days[1], code, factor=0.5)
        quotes[days[4]][code] = make(days[4], code, factor=0.5)
        quotes[days[5]][code] = make(days[5], code, 55)
        quotes[days[2]][codes[0]] = None
        window = [(d, quotes[d]) for d in days[:6]]
        result = prices.daily(window, fixed["rows"][days[0]])
        self.assertAlmostEqual(result["candidates"][code], 10)
        self.assertIsNone(result["candidates"][codes[0]])
        del quotes[days[3]][prices.ETF]
        with self.assertRaises(ValueError):
            prices.daily(window, fixed["rows"][days[0]])

    def test_empty_and_corruption(self):
        fixed, source, scores, quotes, days, codes = sample()
        rows = fixed["rows"][days[2]]
        rows.update(new=[], shown=[])
        result = prices.collect(fixed, source, scores, quotes.__getitem__)
        self.assertEqual(result["summary"]["full"]["common"]["days"], 7)
        self.assertEqual(result["summary"]["full"]["groups"]["shown"]["counts"]["total"], 35)
        rows["shown"] = [codes[4]]
        with self.assertRaises(ValueError):
            prices.pools(rows)
        rows["shown"] = []
        scores["horizons"]["5"]["daily"][days[0]]["companies"]["S01"] = 5
        with self.assertRaises(ValueError):
            prices.collect(fixed, source, scores, quotes.__getitem__)

    def test_main_and_record_check(self):
        fixed, source, scores, quotes, days, _ = sample()
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for folder, record in (("screen-history", fixed), ("scores", scores)):
                prices.save_once(root / folder, days[-1], dict(record, checksum=digest(record)), indent=2)
            args = ["--folder", temp, "--as-of", days[-1], "--from-month", days[0]]
            with patch.object(prices.screen, "inputs", return_value=(root, {}, source, dict.fromkeys(days))), \
                    patch.object(prices.history, "one_day", side_effect=lambda _, d, h: (quotes[d], set(), quotes[d])), \
                    patch.object(prices.light_day, "checked_bar", side_effect=lambda b: b), patch("builtins.print"):
                self.assertEqual(prices.main(args+["--save"]), 0)
                self.assertEqual(prices.main(args), 0)
                path = root / "screen-prices" / (days[-1]+".json")
                value = prices.read(path)
                value["models"] = 1
                path.write_text(json.dumps(value), encoding="utf8")
                with self.assertRaises(ValueError):
                    prices.main(args)
