from copy import deepcopy
import unittest

import team_controls as controls
import team_controls_view as page
from tests.test_team_controls import sample


class ComparisonDisplayTest(unittest.TestCase):
    def setUp(self):
        self.reg, self.first, self.study, self.risk, self.peer = sample()
        self.reg["scheduled"] = ["2026-10-05", *(f"2026-10-{v:02d}" for v in range(6, 25))]
        self.item = self.record(self.study)
        self.status = {n: dict(last=self.reg["scheduled"][n-1], status="not_due") for n in (1, 5, 20)}
        self.origins = {"S01": dict(name="会社1 & <a>"), "S02": dict(name="会社2")}

    def record(self, study):
        data = controls.prepare(self.reg, self.first, study, self.risk, self.peer)
        return controls.checked(self.reg, data, "2026-10-05T08:59:00+09:00")

    def stage(self, n):
        return dict(self.status[n], registration=self.reg["checksum"], date=self.reg["date"], horizon=n,
                    first=self.reg["scheduled"][0], benchmark_pct=0.25, status="measured",
                    companies=dict(S01=dict(pct=2, status="measured"), S02=dict(pct=-1, status="measured")))

    def test_preopen_summary_and_timeline(self):
        html = page.block(self.reg, self.item, self.status, self.origins)
        self.assertIn("まだ採点できる価格がありません", html)
        self.assertIn("会社1 &amp; &lt;a&gt;", html)
        self.assertNotIn("会社1 & <a>", html)
        for n in [1, 5, 20]:
            self.status[n] = self.stage(n)
        html = page.block(self.reg, self.item, self.status, self.origins)
        self.assertEqual(html.count("全候補 +0.50%"), 3)
        for term in ("+1.50ポイント", "+3.00ポイント", "-3.00ポイント", "対象なし", "比較なし",
                     "1306 +0.25%", "20営業日目", "対話　B 逆順"):
            self.assertIn(term, html)
        self.assertNotIn("まだ採点できる", html)

    def test_incomplete_all_candidates_prevents_comparison_and_no_topics(self):
        stage = self.stage(1)
        stage["companies"]["S01"] = dict(status="missing")
        stage["status"] = "partial"
        self.assertIn("価格不足", page.performance(self.item, stage))
        self.assertNotIn("ポイント", page.performance(self.item, stage))
        empty = self.record(dict(state="not_applicable", rows={}, logs=[]))
        self.assertIn("対話なし", page.performance(empty, self.stage(5)))
        risk = deepcopy(self.risk)
        risk["rows"]["S01"]["評価"]["values"][0] = "追跡"
        risk["rows"]["S02"]["評価"]["values"][0] = "慎重"
        self.risk = risk
        self.assertIn("同じ構成", page.performance(self.record(self.study), self.stage(20)))

    def test_cannot_mix_date_registration_and_companies(self):
        for change in (dict(date="wrong"), dict(registration="wrong"), dict(horizon=20),
                       dict(last=self.reg["date"]), dict(companies={})):
            with self.assertRaises(ValueError):
                self.status[1] = dict(self.stage(1), **change)
                page.block(self.reg, self.item, self.status, self.origins)
        with self.assertRaises(ValueError):
            page.block(self.reg, self.item, {}, self.origins)
