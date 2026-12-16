from copy import deepcopy
import unittest

from swing.forward import digest
import team_monthly_claim_view as view
from tests import test_team_monthly_claims as sample


class ClaimViewTest(unittest.TestCase):
    def setUp(self):
        scenario = sample.ClaimsTest()
        scenario.setUp()
        self.source = scenario.source
        self.report = scenario.quality
        self.d = d = scenario.day
        self.source["packets"][d]["rows"]["S01"].update(name="試験<銘柄>",
                                                       research={"signals": {"T1": 1, "B1": -1}})
        self.report["source"] = digest(self.source)
        scenario.issues["B1"].update(response="指摘を認める", observation="高値未満",
                                     check="更新したか", effect="裏付け不足")
        self.data = dict(quality=digest(self.report), horizons=scenario.evaluate())

    def test_summary_paths_and_changed_input(self):
        html = view.render(self.source, self.report, self.data)
        for text in ("試験&lt;銘柄&gt;", "未到来", "初めて該当", "対話後に優先から外れた",
                     "高値未満", "強気の応答　指摘を認める", "最初に上回った日", "先行試験と同じ日"):
            self.assertIn(text, html)
        self.assertNotIn("<script", html)
        self.assertNotIn("<銘柄>", html)
        self.report["daily"].clear()
        with self.assertRaises(ValueError):
            view.render(self.source, self.report, self.data)

    def test_dates_and_company(self):
        modified = deepcopy(self.data)
        modified["horizons"]["5"]["daily"][self.d]["S01"]["code"] = "99880"
        with self.assertRaises(ValueError):
            view.render(self.source, self.report, modified)
        self.source["archive"] = "archive"
        with self.assertRaises(ValueError):
            view.render(self.source, self.report, self.data)

    def test_unresolved_and_first_filing(self):
        self.assertIn("本文", view.financial("F5", dict(status="read_notes")))
        self.assertIn("対象開示なし", view.financial("F2", dict(status="unpublished")))
        info = dict(status="observed", published="2026-02-12T15:30:00+09:00", end="2026-03-31",
                    test="maintained", sign=0)
        html = view.financial("F4", info)
        self.assertIn("同額", html)
        self.assertIn("見直し条件に該当せず", html)
        self.assertIn("2026-02-12 15:30:00", html)
