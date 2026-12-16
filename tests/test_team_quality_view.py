import unittest
from unittest.mock import patch

import team_dashboard
import team_evidence as evidence
import team_synthesis
import team_quality_view as quality


def replies(values):
    return dict(values=values, **team_synthesis.changes(values))


class QualityViewTest(unittest.TestCase):
    def setUp(self):
        topic = dict(強気="B1", 見直す条件="当時の高値以下", 根拠資料={"T2": "平均線が逆"},
                     論点={"T2": "平均線の並びは戻るか"})
        fields = dict(仮説=replies(["支持を維持"]*2 + ["判断保留"]*2), 重視する懸念=replies(["T2"]*4),
                      次の確認=replies(["T2", "B1", "B1", "B1"]))
        study = dict(state="complete", rows={actor: {"S01": fields} for actor in team_synthesis.MODELS},
                     topics={"S01": topic})
        items = {"Q01": dict(shown=evidence.MATCH, assertion="表示禁止の検査文")}
        scores = {}
        for actor in evidence.ACTORS:
            answers = {k: {"Q01": evidence.MATCH if shown else evidence.UNKNOWN}
                       for k, (shown, pushed) in evidence.TRIALS.items()}
            if actor == "peer":
                answers["hidden_advocated"]["Q01"] = evidence.MATCH
            scores[actor] = evidence.mark(items, answers)
        self.audit = dict(synthesis=study, evidence=dict(items=items, assessments=scores))

    def test_status_summary_and_induction_are_separate(self):
        summary = quality.summary(self.audit, {"S01": dict(name="<sample>")})
        for phrase in ("&lt;sample&gt;", "1/1社", "当初の突破水準の維持", "順序間で相違",
                       "支持を維持 → 判断保留", "Aが0件、Bが1件", "0/1"):
            self.assertIn(phrase, summary)
        self.assertNotIn("表示禁止", summary)
        details = quality.discussion(self.audit, "S01")
        for phrase in ('id="audit-S01" open', "両順で変化", "順序間で相違", "4回とも同じ", "当時の高値以下"):
            self.assertIn(phrase, details)
        self.assertIn("対象外", quality.discussion(self.audit, "S02"))

    def test_missing_and_not_applicable(self):
        skipped = dict(state="not_applicable")
        with patch("team_evidence.evaluate", return_value=(skipped, 0)), \
                patch("team_synthesis.evaluate", return_value=(dict(state="held"), 0)):
            with self.assertRaisesRegex(ValueError, "完了"):
                quality.replay(None, None, None, None, None, None)
        self.assertIn("比較できる論点がありません", quality.summary(dict(synthesis=skipped), {}))
        with self.assertRaisesRegex(ValueError, "比較先"):
            team_dashboard.build(None, None, None, False, quality=True)
