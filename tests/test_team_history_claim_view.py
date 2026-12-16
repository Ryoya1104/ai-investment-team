from copy import deepcopy
import unittest

import team_history_claim_view as page
import team_history_claims as study
import team_history_view
from tests import test_team_history_claims as fixture
from tests.test_team_history_view import sample


class ClaimDisplayTest(unittest.TestCase):
    def setUp(self):
        self.f = fixture.ClaimsTest()
        self.f.setUp()
        self.periods = {}
        for n in (1, 5, 20):
            daily = {self.f.day: self.f.report(n)}
            self.periods[str(n)] = dict(daily=daily, summary=study.summarize(daily))

    def test_show_the_first_failure_even_after_recovery(self):
        day = self.f.day
        html = page.per_day(self.periods, day, {"S01": {"name": "<unsafe>"}})
        self.assertIn("全日維持", html)
        self.assertIn("最終日には回復", html)
        self.assertIn("初めて該当　" + self.f.days[101], html)
        self.assertIn("&lt;unsafe&gt;", html)
        text = page.summary_box(self.periods, team_history_view.CAPTIONS)
        for value in ("1/1件", "対話を追加", "A 通常順", "B 逆順", "対象なし", "支持を弱める",
                      "判断保留", "維持して下落", "該当して上昇", "価格の予測や売買の正答率"):
            self.assertIn(value, text)
        self.assertEqual(page.reached(dict(measured=0, total=1)), "未測定")
        self.assertEqual(page.reached(dict(measured=0, total=0)), "対象なし")

    def test_held_does_not_show_recovery_and_old_scores_fail(self):
        periods = deepcopy(self.periods)
        for group in periods.values():
            group["daily"][self.f.day] = dict(state="held", rows={})
            group["summary"] = study.summarize(group["daily"])
        self.assertEqual(page.per_day(periods, self.f.day, {"S01": {"name": "例"}}), "")
        self.assertIn("検査できる強気の根拠はありません", page.summary_box(periods, team_history_view.CAPTIONS))
        data, series, reports = sample()
        with self.assertRaises(ValueError):
            team_history_view.render(data, series, reports, claims=dict(scores="incorrect"))
