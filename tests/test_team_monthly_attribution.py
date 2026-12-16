from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_monthly_attribution as attrib
import team_monthly_cash as cash
import team_monthly_comparison as compare
import team_monthly_score as scores
from team_session import fixed
from tests.test_team_history_score import dataset
from tests.test_team_monthly_cash import window


def sample():
    source, old, market = dataset()
    days = list(old)
    source["overlap"] = days[:1]
    for r in old.values():
        r["reused"] = []
    old[days[1]]["initial"]["rows"]["S01"]["統括"]["評価"] = "慎重"
    chart = scores.summarize(source, old, market)
    raw = {d: {c: dict(O=b.o, C=b.c, AdjFactor=b.factor) for c, b in bars.items()}
           for d, bars in market.items()}
    return source, old, chart, raw


class AttributionTest(unittest.TestCase):
    def test_contributions_with_differing_weights(self):
        row = dict(companies=dict(S01=4, S02=-2, S03=10, S04=6), benchmark_pct=2,
                   groups=dict(lead=dict(members=["S01", "S03", "S04"]), single=dict(members=["S01", "S02"])))
        keys = attrib.PAIRS["chart_gap"]
        result = attrib.decompose(row, keys, 20/3-1)
        self.assertAlmostEqual(result["terms"]["common"], -1/3)
        self.assertAlmostEqual(result["terms"]["removed"], 2)
        self.assertAlmostEqual(result["terms"]["added"], 4)
        row["benchmark_pct"] = 3
        changed = attrib.decompose(row, keys, result["gap"])
        self.assertAlmostEqual(changed["terms"]["removed"], 2.5)
        with self.assertRaises(ValueError):
            attrib.decompose(row, keys, 0)
        for members in ([], ["S01", "S01"], ["S09"]):
            row["groups"]["lead"]["members"] = members
            with self.assertRaises(ValueError):
                attrib.decompose(row, keys, 0)

    def test_gaps_in_price_do_not_count_as_losses_or_zero(self):
        source, old, chart, raw = sample()
        days = list(old)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            cash.plan(root, source, save=True)
            fixed(root / "scores", source["date"], chart, True)
            args = root, (source, {}, None)
            with patch("team_monthly_score.evaluate", return_value=(chart, old)), \
                    patch("team_monthly_check.raw_prices", return_value=raw):
                cash.evaluate(*args, save=True)
                result = attrib.evaluate(*args, save=True)
                self.assertEqual(result, attrib.evaluate(*args))
            report = result["pairs"]["chart_gap"]
            full = report["returns"]["5"]["summary"]["full"]
            new = report["returns"]["5"]["summary"]["new_dates"]
            self.assertEqual(full["days"], 6)
            self.assertEqual(full["changed"], 6)
            self.assertEqual((new["days"], new["positive"]), (5, 5))
            self.assertIn(days[1], new["excluded"])
            self.assertAlmostEqual(full["mean"], 3)
            self.assertEqual(len(full["excluding_one"]), 6)
            self.assertEqual(report["amounts"]["full"]["days"], 7)
            self.assertNotIn(days[0], report["amounts"]["new_dates"]["daily"])
            self.assertEqual(report["amounts"]["full"]["daily"][days[1]]["companies"]["S02"]["choice"], "removed")

    def test_common_subset_and_changed_choices(self):
        source, old, chart, raw = sample()
        after = deepcopy(old)
        for r in after.values():
            pair = r["initial"]["rows"]
            pair["S01"]["統括"] = dict(評価="慎重")
            pair["S02"]["統括"] = dict(評価="追跡")
        extra = dict(date=source["date"], horizons={})
        for h, record in chart["horizons"].items():
            rows = {d: compare.match(r, after[d]) for d, r in record["daily"].items()}
            targets = dict(full=list(old), new_dates=list(old)[1:])
            extra["horizons"][h] = dict(daily=rows, not_due=record["not_due"],
                                        comparisons={k: compare.compare(rows, v) for k, v in targets.items()})
        money = cash.simulate(source, {"date": source["date"]}, chart, raw, extra)
        results = attrib.analyze(source, extra, money, True)["pairs"]
        shifts = dict(chart_gap=3, filing_gap=-3, single_shift=0, lead_shift=-6)
        for k, v in shifts.items():
            metrics = results[k]["returns"]["5"]["summary"]["full"]
            self.assertEqual(metrics["days"], 6)
            self.assertAlmostEqual(metrics["mean"], v)
            self.assertEqual(metrics["changed"], 6 if v else 0)
            self.assertEqual(results[k]["amounts"]["new_dates"]["days"], 6)
        extra["horizons"]["5"]["comparisons"]["full"]["dates"].pop()
        with self.assertRaises(ValueError):
            attrib.analyze(source, extra, money, True)
        money["extra"] = digest(extra)
        with self.assertRaises(ValueError):
            attrib.analyze(source, extra, money, True)

    def test_an_unfunded_addition_is_distinct_from_a_funded_change(self):
        row, data = window()
        keys = attrib.PAIRS["chart_gap"]
        row["groups"] = {keys[0]: ["S01", "S02"], keys[1]: ["S01", "S02", "S03", "S04"]}
        runs = {k: cash.account({"0": row}, k, 5, "forward", data) for k in keys}
        account = dict(runs=dict(forward_5=runs), dates=["0"])
        prices = {"0": dict(companies=row["codes"], groups={k: dict(members=row["groups"][k]) for k in keys})}
        result = attrib.cash_effect(account, prices, keys)
        self.assertEqual((result["changed"], result["allocated_changed"]), (1, 0))
        self.assertEqual(D(result["relative"]), 0)
        additions = result["daily"]["0"]["companies"]
        self.assertEqual(additions["S03"]["allocation"], "neither")
        self.assertEqual(additions["S03"]["after_skip"], "slots")
        self.assertEqual(additions["S04"]["after_skip"], "outside")
        runs[keys[0]]["totals"]["etf"] = "500"
        with self.assertRaises(ValueError):
            attrib.cash_effect(account, prices, keys)
        del runs[keys[1]]["history"]["0"]["skipped"]["S03"]
        with self.assertRaisesRegex(ValueError, "理由"):
            attrib.cash_effect(account, prices, keys)
        self.assertEqual(attrib.summarize({}, None, {}), dict(days=0, excluded={}))
