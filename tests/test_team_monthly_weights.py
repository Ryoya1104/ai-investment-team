from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from earnings_study import read
import team_monthly_attribution as attribution
import team_monthly_cash as cash
import team_monthly_comparison as comparison
import team_monthly_weights as weights
from team_session import fixed
from tests.test_team_monthly_attribution import sample


def comparisons():
    source, prior, chart, raw = sample()
    after = deepcopy(prior)
    for outcome in after.values():
        pair = outcome["initial"]["rows"]
        pair["S01"]["統括"] = dict(評価="慎重")
        pair["S02"]["統括"] = dict(評価="追跡")
    extra = dict(date=source["date"], horizons={})
    for h, sample_rows in chart["horizons"].items():
        rows = {d: comparison.match(r, after[d]) for d, r in sample_rows["daily"].items()}
        dates = dict(full=list(prior), new_dates=list(prior)[1:])
        groups = {name: comparison.compare(rows, days) for name, days in dates.items()}
        extra["horizons"][h] = dict(daily=rows, not_due=sample_rows["not_due"], comparisons=groups)
    money = cash.simulate(source, {"date": source["date"]}, chart, raw, extra)
    effects = attribution.analyze(source, extra, money, True)
    return extra, money, effects


class TestWeights(unittest.TestCase):
    def test_all_stages_and_empty_account(self):
        prices = dict(a=10, b=-10, c=1, d=7)
        group = dict(members=list(prices), status="measured", pct=2)
        month = dict(start=200000, end=194840, gross=-5000, fees=160, net=-5160, invested=150000,
                     skipped={"c": "slots", "d": "outside"}, selected=["a", "b"],
                     legs={"a": dict(principal=50000, gross=5000, fees=50, net=4950),
                           "b": dict(principal=100000, gross=-10000, fees=110, net=-10110)})
        out = weights.one_month(prices, group, month)
        v = out["levels"]
        self.assertEqual([D(v[k]) for k in weights.STAGES], [6000, 1000, 0, 0, -10000, -7500, -5000, -5160])
        changed = dict(month, gross=0, fees=0, net=0, end=200000, invested=0, legs={},
                       skipped=dict(month["skipped"], a="opening", b="opening"))
        empty = weights.one_month(prices, group, changed)
        self.assertEqual(empty["members"]["filled"], [])
        self.assertEqual(D(empty["levels"]["net"]), 0)
        with self.assertRaises(ValueError):
            weights.one_month(dict(prices, b=-9), group, month)
        with self.assertRaises(ValueError):
            weights.one_month(prices, group, dict(month, selected=["b"]))

    def test_original_history_and_unmeasured_month(self):
        extra, money, effects = comparisons()
        data = weights.analyze(extra, money, effects)
        first = data["results"]["full"]["chart_gap"]["forward_5"]
        self.assertEqual(first["summary"]["months"], 6)
        self.assertEqual(len(first["summary"]["excluded"]["money_only"]), 1)
        self.assertEqual(data["results"]["new_dates"]["lead_shift"]["reverse_0"]["summary"]["months"], 5)
        values = [D(r["gaps"]["net"]) for r in first["rows"].values()]
        omit = first["summary"]["gaps"]["net"]["omit_one"]
        self.assertEqual(list(map(D, omit)), [sum(values)-max(values), sum(values)-min(values)])
        for scope in data["results"].values():
            for k, g in scope.items():
                self.assertEqual(len(g), 6)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixed(folder / "publications" / "comparisons", extra["date"], extra, True)
            fixed(folder / "cash-with-filings", extra["date"], money, True)
            with patch.object(attribution, "evaluate", return_value=effects), \
                    patch.object(attribution, "load", return_value=(folder, None, True)):
                args = ["--folder", tmp, "--from-month", "2025-01-01", "--as-of", extra["date"]]
                self.assertEqual(weights.main([*args, "--save"]), 0)
                self.assertEqual(weights.evaluate(folder, None, True), (data, money))
                self.assertEqual(read(folder/"weights"/(extra["date"]+".json")), data)
        money.update(date="2020-01-01")
        with self.assertRaises(ValueError):
            weights.analyze(extra, money, effects)
