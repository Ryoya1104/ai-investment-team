from contextlib import redirect_stdout
from dataclasses import replace
from decimal import Decimal as D
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_priority_exits as exits
from tests.test_team_prices import bar
from tests.test_team_priority_score import fixture

CODE = "10010"
GATE = dict(status="passed", shares=100, limit=1000, stop=950, width=50)
FIRST = "2026-11-02"


def series():
    dates = [f"2026-11-{day:02}" for day in (2, 4, 5, 6, 9, 10)]
    return [replace(bar(d, CODE, 1000, 1000), h=1010, l=990) for d in dates]


def trade(bars, method="hold", *, price="opening", mark="trigger", cost="0"):
    return exits.trade(bars, GATE, D(150000), D(cost), (price, method, "close" if method == "hold" else mark))


def comparison():
    args = fixture()
    for item in args[1]["daily"][FIRST].values():
        if item["screen"]["status"] == "passed":
            item["screen"] = GATE.copy()
    base = exits.score.calculate(*args)
    prices = {d: {k: replace(bar(d, k, v["O"], v["C"]), l=min(990, v["C"]), h=max(1010, v["C"]))
                  for k, v in session.items()} for d, session in args[5].items()}
    return base, args[1], prices


class ExitTests(unittest.TestCase):
    def test_intraday_order_and_late_price(self):
        bars = series()
        bars[1] = replace(bars[1], h=1120, l=980, c=1090)
        bars[2] = replace(bars[2], o=1030, h=1050, l=970, c=1010)
        for price in ("opening", "limit"):
            high = trade(bars, "high_first", price=price)
            low = trade(bars, "low_first", price=price)
            self.assertEqual((high["price"], high["days"], high["reason"]), ("1070", 1, "stop"))
            self.assertEqual((low["price"], low["days"], low["reason"]), ("1030", 2, "gap"))
            later = trade(bars, "high_first", price=price, mark="close")
            self.assertEqual((later["price"], later["reached"]), ("1090", "1070"))
            self.assertEqual(trade(bars, "fixed", price=price)["reason"], "time")

    def test_limit_touch_or_missed_and_high_not_used(self):
        bars = series()
        bars[1] = replace(bars[1], o=1040, h=1200, l=1000, c=1010)
        for method in ("high_first", "low_first"):
            hit = trade(bars, method, price="limit")
            self.assertEqual((hit["fill"], hit["reason"], hit["intraday"]), ("1000", "time", True))
            self.assertEqual(trade(bars, method, price="through")["reason"], "touch")
        self.assertTrue(trade(bars)["wide"])
        bars[1] = replace(bars[1], l=1001)
        self.assertEqual(trade(bars, price="limit")["reason"], "not_reached")

    def test_stop_at_entry_gap_on_later_day_and_fees(self):
        bars = series()
        bars[1] = replace(bars[1], o=900, h=925, l=890, c=920)
        item = trade(bars, "fixed", cost="0.0005")
        self.assertTrue(item["at_stop"])
        self.assertEqual((item["reason"], D(item["net"]), D(item["entry_risk"])), ("entry_gap", D(-90), D(0)))
        bars = series()
        bars[2] = replace(bars[2], o=900, h=960, l=890, c=920)
        item = trade(bars, "fixed", cost="0.0005")
        self.assertEqual((item["price"], D(item["net"])), ("900", D(-10095)))
        self.assertTrue(item["beyond_cap"])

    def test_locked_market_and_split_do_not_imply_a_fill(self):
        bars = series()
        bars[1] = bar(bars[1].date, CODE, 1060, 1060)
        self.assertEqual(trade(bars, price="limit")["reason"], "locked_up")
        bars = series()
        bars[1] = bar(bars[1].date, CODE, 900, 900)
        bars[2] = replace(bars[2], o=925, l=910)
        self.assertEqual(trade(bars, "fixed")["days"], 2)
        bars = series()
        bars[-1] = bar(bars[-1].date, CODE, 900, 900)
        self.assertEqual(trade(bars)["state"], "unresolved")
        bars[2] = replace(bars[2], factor=.5)
        self.assertEqual(trade(bars)["reason"], "split")

    def test_all_scenarios_and_original(self):
        base, verified, market = comparison()
        result = exits.simulate(base, verified, market)
        self.assertEqual(len(result["runs"]), 3)
        for key, records in result["runs"].items():
            self.assertEqual(len(records), 21)
            for arm in exits.score.PRIORITY:
                actual = records[exits.BASIS][arm]
                old = base["results"]["full"]["runs"][key][arm]
                self.assertEqual(D(actual["net"]), D(old["net"]))
        self.assertEqual(result.pop("checksum"), digest(result))
        base["results"]["full"]["runs"]["forward_5"]["single"]["net"] = "1"
        base.pop("checksum")
        base["checksum"] = digest(base)
        with self.assertRaises(ValueError):
            exits.simulate(base, verified, market)

    def test_missing_day_or_company_and_bad_ohlc(self):
        base, verified, market = comparison()
        market["2026-11-04"].pop(CODE)
        with self.assertRaises(ValueError):
            exits.simulate(base, verified, market)
        bars = series()
        bars[1] = replace(bars[1], h=500)
        with self.assertRaises(ValueError):
            trade(bars)
        with self.assertRaises(ValueError):
            trade(series()[:-1])

    def test_save_and_replay(self):
        base, verified, market = comparison()
        with TemporaryDirectory() as folder:
            root = Path(folder)/"calendar-review"/"priority"/"2026-11-10"
            bundle = root, None, None, verified, None, market
            args = ["--as-of", "2026-11-10", "--from-month", "2026-11-01", "--snapshot", "2026-11-12",
                    "--folder", folder, "--archive", folder]
            with (patch.object(exits.score, "evaluate", return_value=(base, bundle, {})), redirect_stdout(StringIO())):
                self.assertEqual(exits.main(args+["--save"]), 0)
                self.assertEqual(exits.main(args), 0)
