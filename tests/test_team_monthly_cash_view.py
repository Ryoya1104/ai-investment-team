from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_monthly_cash as cash
import team_monthly_cash_view as view
import team_monthly_score as scores
from tests.test_team_history_score import dataset
from tests.test_team_monthly_view import Page


class ViewTest(unittest.TestCase):
    def setUp(self):
        self.source, records, market = dataset()
        self.days = list(records)
        self.source["overlap"] = self.days[:1]
        records[self.days[0]]["reused"] = []
        records[self.days[1]] = dict(state="held", logs=[])
        records[self.days[2]]["initial"]["rows"]["S01"]["統括"]["評価"] = "判断保留"
        for packet in self.source["packets"].values():
            for v in packet["rows"].values():
                v["name"] = "発行会社<script>"
        raw = {d: {c: dict(O=b.o, C=b.c, AdjFactor=b.factor) for c, b in bars.items()}
               for d, bars in market.items()}
        chart = scores.summarize(self.source, records, market)
        with TemporaryDirectory() as folder:
            self.plan = cash.plan(Path(folder), self.source, save=True)
        self.record = cash.simulate(self.source, self.plan, chart, raw)

    def test_offline_report_both_samples_all_costs(self):
        with patch("subprocess.run", side_effect=AssertionError):
            raw = view.render(self.source, self.plan, self.record)
        for word in ("30万円", "追跡なし", "0.10%", "0.05%", "0.00%", "価格ずれ", "同額のETF",
                     "発行会社&lt;script&gt;", "日足の評価不足", "最大下落", "全月　6か月", "既に調べた日を除く　5か月"):
            self.assertIn(word, raw)
        page = Page()
        page.feed(raw)
        self.assertEqual(len(page.ids), len(set(page.ids)))
        self.assertTrue(all(v.startswith("#") and v[1:] in page.ids for v in page.links))
        self.assertFalse(page.src)
        self.assertFalse(page.elements & {"script", "link", "form", "iframe"})

    def test_mismatch_of_balance_or_plan(self):
        item = deepcopy(self.record)
        group = item["results"]["new_dates"]["runs"]["reverse_10"]["chart_single"]
        group["history"][self.days[-1]]["start"] = "1"
        with self.assertRaises(ValueError):
            view.render(self.source, self.plan, item)
        with self.assertRaises(ValueError):
            view.render(self.source, dict(self.plan, lot=50), self.record)
        self.assertEqual(view.yen("0.5", True), "+1円")
        self.assertEqual(view.yen("-0.4", True), "0円")
