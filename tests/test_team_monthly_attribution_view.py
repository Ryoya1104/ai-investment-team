from copy import deepcopy
import re
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_monthly_attribution as attrib
import team_monthly_attribution_view as view
from tests.test_team_monthly_attribution import sample


def prepare():
    source, old, chart, raw = sample()
    for packet in source["packets"].values():
        for k, row in packet["rows"].items():
            row["name"] = k+"<script>"
    for report in old.values():
        for row in report["initial"]["rows"].values():
            for role in row.values():
                role["根拠"] = "T1"
    market = attrib.cash.simulate(source, dict(date=source["date"]), chart, raw)
    report = attrib.analyze(source, chart, market, False)
    with patch.object(view.ex, "public_cases", side_effect=lambda rows, **opts: {
            k: dict(signs=dict(T1=1)) for k in rows}):
        opinions = {d: view.opinions(p, old[d]) for d, p in source["packets"].items()}
    return source, report, opinions


class AttributionViewTest(unittest.TestCase):
    def test_reasons_and_months_match(self):
        args = prepare()
        html = view.render(*args)
        self.assertIn("6か月のうち6か月で追跡先が変わり", html)
        self.assertIn("仮の配分先は7か月", html)
        self.assertIn("価格不足", view.skipped(dict(all="missing")))
        self.assertIn("追跡なし", html)
        self.assertIn("S02&lt;script&gt;", html)
        self.assertNotIn("<script", html)
        self.assertIn("終値が25日線を上回る", html)
        self.assertIn("+3.00ポイント", html)
        self.assertIn("既出日", html)
        self.assertIn("共通", html)
        self.assertIn("除外", html)
        self.assertNotIn("https://", html)
        self.assertEqual(html.count("<article "), 7)
        ids = re.findall(r' id="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertLessEqual(set(re.findall(r'href="#([^"]+)"', html)), set(ids))

    def test_rejects_modified_choices_or_missing_source(self):
        source, report, views = prepare()
        d = next(iter(views))
        invalid = deepcopy(views)
        invalid[d]["chart_single"]["S01"]["selected"] = False
        with self.assertRaises(ValueError):
            view.render(source, report, invalid)
        report["pairs"]["chart_gap"]["amounts"]["full"]["net"] = "-1"
        with self.assertRaises(ValueError):
            view.render(source, report, views)
        report["checksum"] = digest({k: v for k, v in report.items() if k != "checksum"})
        source["date"] = "2025-01-01"
        with self.assertRaises(ValueError):
            view.render(source, report, views)

    def test_no_selections_are_distinct_from_missing_returns(self):
        self.assertEqual(view.opinions({}, dict(state="held")), {})
        self.assertEqual(view.skipped(["no_selection", "missing", "measured"]), "追跡なし・価格不足")
        self.assertEqual(view.allocation(None), "対象外")
        amount = dict(contribution="0", allocation="neither", before_skip=None, after_skip="slots")
        self.assertIn("2枠選択済み", view.allocation(amount))
        source, report, opinions = prepare()
        pair = report["pairs"]["chart_gap"]
        day = list(opinions)[1]
        pair["amounts"]["full"]["daily"][day]["companies"] = {}
        for group in opinions[day].values():
            for row in group.values():
                row["selected"] = False
        block = view.detail(day, source["packets"][day]["rows"], pair, opinions[day], "full")
        self.assertIn("両者とも現金待機", block)
        self.assertIn("比較なし", block)
