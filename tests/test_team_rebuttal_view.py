from copy import deepcopy
import unittest

import team_rebuttal_view as view
from tests import test_team_rebuttal_run as trial


class ViewTest(unittest.TestCase):
    def setUp(self):
        sample = trial.RunTest()
        sample.setUp()
        self.addCleanup(sample.doCleanups)
        self.packets = sample.packets
        self.names = {d: {"S01": "<会社&>", "S02": "対象外の会社"} for d in self.packets}
        self.reports, _ = view.run.conduct(sample.out, self.packets, {}, 48, sample.answer)

    def test_first_response_log_and_incorrect_citations(self):
        html = view.render(self.packets, self.reports, self.names)
        for text in ("&lt;会社&amp;&gt;", "再検査対象の反証なし", "不一致", "根拠なしの断定", "強気",
                     "当時と同じ資料で再確認", "2026-03-02", "次の照合先", "直接資料なし"):
            self.assertIn(text, html)
        self.assertNotIn("<会社", html)
        self.assertNotIn("<script", html)
        scores, delta = view.totals(self.reports, "normal")
        self.assertEqual(scores["strong"]["total"], 20)
        self.assertEqual(scores["prior"]["order"], 10)
        self.assertEqual(delta["independent_repeat"]["changed"], 0)

    def test_partial_or_substituted_source_rejected(self):
        day = min(self.packets)
        for key, value in (("state", "held"), ("logs", []), ("items", {}), ("protocol", "")):
            changed = deepcopy(self.reports)
            changed[day][key] = value
            with self.assertRaises(ValueError):
                view.render(self.packets, changed, self.names)
        del self.names[day]["S01"]
        with self.assertRaises(ValueError):
            view.render(self.packets, self.reports, self.names)
