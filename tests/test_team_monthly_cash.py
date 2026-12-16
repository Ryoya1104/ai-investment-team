from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_monthly_cash as cash
import team_monthly_score as scores
from tests.test_team_history_score import dataset


def window():
    labels = ("S01", "S02", "S03", "S04")
    codes = dict(zip(labels, ("10010", "10020", "10030", "10040")))
    data = {str(i): {c: {"O": 1000, "C": 1000, "AdjFactor": 1}
                     for c in [*codes.values(), "13060"]} for i in range(6)}
    data["5"]["10010"]["C"] = 1250
    data["5"]["10020"]["C"] = 900
    data["5"]["13060"]["C"] = 1050
    data["2"]["10010"]["C"] = 800
    data["0"]["10040"]["C"] = 1501
    entry = dict(groups={"all": list(labels)}, codes=codes, sessions=list("12345"))
    return entry, data


class CashTest(unittest.TestCase):
    def test_selection_and_costs_before_opening(self):
        row, data = window()
        r = cash.account({"0": row}, "all", 5, "forward", data)
        self.assertEqual(r["history"]["0"]["selected"], ["S01", "S02"])
        self.assertEqual(r["reasons"], dict(outside=1, slots=1))
        self.assertEqual(D(r["totals"]["fees"]), D("207.5"))
        self.assertEqual(D(r["totals"]["etf"]), D(9795))
        self.assertEqual(D(r["net"]), D("14792.5"))
        self.assertEqual(r["positions"], 2)
        self.assertEqual(r["legs"], dict(positive=1, negative=1, zero=0))
        self.assertEqual(D(r["drawdown_pct"]), D(20100)*100/300000)
        b = cash.account({"0": row}, "all", 0, "reverse", data)
        self.assertEqual(b["history"]["0"]["selected"], ["S03", "S02"])
        self.assertEqual(D(b["net"]), -10000)
        data["1"]["10010"]["O"] = 1500
        revised = cash.account({"0": row}, "all", 5, "forward", data)
        self.assertEqual(revised["positions"], 1)
        self.assertEqual(list(revised["history"]["0"]["legs"]), ["S02"])
        self.assertEqual(revised["reasons"]["opening"], 1)
        self.assertEqual(D(revised["net"]), -10095)

    def test_adjustments_and_intervening_loss(self):
        row, data = window()
        data["1"]["10010"]["AdjFactor"] = 0.2
        data["2"]["10010"].update(AdjFactor=0.5, C=400)
        data["5"]["10010"]["C"] = 625
        result = cash.account({"0": row}, "all", 0, "forward", data)
        self.assertEqual(D(result["net"]), 15000)
        self.assertEqual(result["history"]["0"]["legs"]["S01"]["events"], ["2"])
        data["5"]["10010"]["C"] = 250
        data["0"]["10010"]["C"] = 1450
        account = cash.account({"0": row, "6": row}, "all", 0, "forward", {**data, "6": data["0"]})
        self.assertEqual(D(account["history"]["6"]["start"]), 240000)
        self.assertEqual(account["history"]["6"]["selected"], ["S02", "S03"])
        self.assertEqual(D(account["net"]), -70000)

    def test_insufficient_data_is_not_uninvested_cash(self):
        source, records, market = dataset()
        days = list(records)
        source["overlap"] = days[:1]
        records[days[0]]["reused"] = []
        records[days[1]] = dict(state="held", logs=[])
        records[days[2]]["initial"]["rows"]["S01"]["統括"]["評価"] = "判断保留"
        raw = {d: {c: dict(O=b.o, C=b.c, AdjFactor=b.factor) for c, b in bars.items()}
               for d, bars in market.items()}
        chart = scores.summarize(source, records, market)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = root, (source, {}, None)
            with self.assertRaises(ValueError):
                cash.evaluate(*args)
            plan = cash.plan(root, source, save=True)
            with patch("team_monthly_score.evaluate", return_value=(chart, records)), \
                    patch("team_monthly_check.raw_prices", return_value=raw):
                result = cash.evaluate(*args, save=True)
                self.assertEqual(result, cash.evaluate(*args))
                stats = result["results"]["full"]["runs"]["forward_5"]["chart_lead"]
                self.assertEqual(stats["months"], 6)
                self.assertEqual(stats["active"], 5)
                self.assertEqual(stats["no_selection"], 1)
                self.assertEqual(stats["unused"], 0)
                self.assertNotIn(days[0], result["results"]["new_dates"]["dates"])
                self.assertEqual(result["excluded"], {days[1]: "chart_incomplete"})
                with patch("team_monthly_cash.LOT", 1), self.assertRaises(ValueError):
                    cash.evaluate(*args)
            self.assertEqual(plan["capital"], 300000)
        self.assertEqual(cash.account({}, "all", 5, "forward", raw)["status"], "no_months")

    def test_exceeds_budget_or_reference_not_in_sync(self):
        row, data = window()
        for code in row["codes"].values():
            data["0"][code]["C"] = 2000
        r = cash.account({"0": row}, "all", 5, "forward", data)
        self.assertEqual((r["unused"], r["active"], r["no_selection"]), (1, 0, 0))
        self.assertEqual(sum(r["monthly"].values()), 0)
        with self.assertRaises(ValueError):
            cash.account({"0": row}, "all", 15, "forward", data)
        source, records, _ = dataset()
        source["overlap"] = []
        _, _, market = dataset()
        chart = scores.summarize(source, records, market)
        extra = deepcopy(chart)
        first = next(iter(records))
        extra["horizons"]["5"]["daily"][first]["last"] = first
        with self.assertRaises(ValueError):
            cash.periods(source, chart, extra)
