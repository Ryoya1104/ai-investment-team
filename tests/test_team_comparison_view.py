import json
import unittest
from unittest.mock import patch

import team_comparison_view as view
import team_dashboard as page
import team_dialogue as dialogue
import team_peer as peer
from tests.test_team_peer import PeerFixture


class ComparisonViewTest(PeerFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.args = self.root, self.plan, self.cases, self.base, {}, "second-model"

        def other(model, job):
            data = json.loads(self.script(job))
            if job["name"] in ("first", "reverse", "again"):
                data["S01"]["F2"] = "別の懸念"
            return self.wrap(json.dumps(data))
        peer.evaluate(*self.args, 6, other)

    def answer(self, model, job):
        data = {k: {name: field["enum"][-1] for name, field in item["properties"].items()}
                for k, item in job["schema"]["properties"].items()}
        if job["name"] == "after":
            data["S01_F2"]["影響"] = "裏付け不足"
        if job["name"] == "control":
            data["S03_F1"]["影響"] = "中立"
        return self.wrap(json.dumps(data))

    def test_compare_preserves_control_and_reassessment(self):
        dialogue.evaluate(*self.args, 5, self.answer)
        with patch("subprocess.run", side_effect=AssertionError):
            result = view.replay(*self.args)
        rows = {label: dict(name="<example>") for label in self.cases}
        summary = view.summary(result, self.plan, rows)
        self.assertIn('href="#compare-S01"', summary)
        self.assertIn("&lt;example&gt;", summary)
        self.assertIn("相手の意見を見ずに再回答　1/", summary)
        self.assertIn("応答を読んだ後　1/", summary)

        def show(label):
            row = self.base["comparison"]["rows"][label]
            return view.company(label, self.cases[label], row, self.original, result)
        text = show("S01")
        self.assertIn('id="compare-S01" open', text)
        self.assertIn("別の懸念 3回", text)
        self.assertIn("裏付け不足", text)
        self.assertIn("再回答の対照　Bの初回と同じ", text)
        self.assertIn("再回答の対照　関係不明・中立", show("S03"))
        self.assertIn("対話は対象外", show("S06"))
        settings = dict(self.plan, settings=dict(cli="test"))
        budget = dict(capital=1, risk_pct=1, positions=1, earnings_days=1)
        method = page.methodology(self.base["logs"], settings, None, budget, "key",
                                  (self.original, dict(logs=[])), result)
        self.assertIn("合計30回", method)
        self.assertIn("A　first-model（21回）", method)
        self.assertIn("B　second-model（9回）", method)
        more = {"logs": [dict(log, actor="peer") for log in self.base["logs"][:2]]}
        audit = dict(evidence=more, synthesis=more)
        full = page.methodology(self.base["logs"], settings, None, budget, "source-fingerprint",
                                (self.original, dict(logs=[])), result, audit)
        self.assertIn("合計34回", full)
        self.assertIn("B　second-model（13回）", full)
        self.assertIn("<dd>source-fingerpri</dd>", full)
        self.assertEqual(len(self.base["logs"]), 14)

    def test_pending_does_not_look_like_no_disagreement(self):
        with self.assertRaises(ValueError):
            page.build(None, None, None, False, peer_model="second-model")
        dialogue.evaluate(*self.args, 2, self.answer)
        with self.assertRaisesRegex(ValueError, "保留"):
            view.replay(*self.args)
        self.assertEqual(view.summary(None, self.plan, {}), "")
        self.assertIn("利益への寄与　資料不足", view.verdict(dict(関連="別の論点", 影響="影響不明", 業績への寄与="資料不足")))
