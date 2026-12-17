from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_daily_review as daily
import team_support_lead_view as view
import team_support_view as support
from tests.test_team_support_lead import answer, example, sample


def checked(root, two=False):
    args = example(two)
    group = view.lead.group_for(*args[:4])
    bundle = sample(root, group)
    _, _, samples, prior, _ = bundle
    day, = samples
    tested = {day: args[3]}
    names = {k: dict(name="機械<会社>"+k) for k in group["cases"]}
    prior.update(daily={day: dict(companies=names)})
    samples[day][0]["checked"] = digest(tested[day])

    def run(model, job):
        return dict(text=answer(job, True), ms=1, input_tokens=1, output_tokens=1,
                    cached_input_tokens=0, reported_model=None)
    view.lead.conduct(bundle, view.lead.required(samples), run)
    return bundle, day, tested


class ReactionTests(unittest.TestCase):
    def test_prompt_response_and_other_company(self):
        with TemporaryDirectory() as folder:
            bundle, day, tested = checked(Path(folder), True)
            notes, summary = view.compare(bundle, tested)
            self.assertEqual(set(notes), {(day, "S01"), (day, "S02")})
            self.assertIn("延べ2社", summary)
            self.assertIn("修正後に一貫して変わったのは2社", summary)
            html = notes[day, "S01"]
            for term in ("修正前後で一貫して変化", "統括は変更前の3回を再利用", "修正後（両順共通）",
                         "議論を修正しなかった会社", "機械&lt;会社&gt;S02", "留保だけ", "優先なし", "慎重", "追跡"):
                self.assertIn(term, html)
            self.assertNotIn("機械<会社>", html)
            self.assertEqual(html.count("<table"), 2)
            tested[day]["state"] = "other"
            with self.assertRaises(ValueError):
                view.compare(bundle, tested)

    def test_unconfirmed_not_counted_as_successful(self):
        with TemporaryDirectory() as folder:
            bundle = sample(Path(folder), {})
            day, = bundle[2]
            tested = {day: dict(state="partial")}
            bundle[2][day][0]["checked"] = digest(tested[day])
            bundle[4][day] = ["S01_T2", "S01_T3"]
            notes, summary = view.compare(bundle, tested)
            self.assertEqual(len(notes), 1)
            self.assertIn("統括への提示は保留", notes[day, "S01"])
            self.assertIn("延べ0社　／　保留1社", summary)

    def test_primary_and_secondary_have_separate_overlaps(self):
        earlier, previous, *_ = example()
        row = earlier["team"]["S01"]
        self.assertIn("初回の反証への再応答、全論点の追加検査の1件で根拠が重複",
                      daily.overlap("S01", row, previous))
        row["再応答"]["追加根拠"] = "T4"
        note = daily.overlap("S01", row, previous)
        self.assertIn("全論点の追加検査の1件", note)
        self.assertNotIn("初回の反証", note)
        previous["rounds"]["response"]["S01_T2"]["応答"] = view.lead.study.talk.ADMIT
        self.assertFalse(daily.overlap("S01", row, previous))

    def test_no_different_source(self):
        args = type("Options", (), {"support_lead": True})()
        with patch.object(view.lead, "inputs", return_value=("verified", "paired")):
            self.assertEqual(support.source(args), ("verified", "paired"))

    def test_forced_priority_and_eligible_company_are_distinct(self):
        group = view.lead.group_for(*example()[:4])
        case = group["cases"]["S01"]
        case["gate"] = "unknown_schedule"
        self.assertIn("決算予定が全社未確認", view.priority_scope(group))
        case["gate"] = "passed"
        self.assertIn("1社と留保", view.priority_scope(group))
        group["team"]["S01"]["リスク"]["確認"] = "要確認"
        self.assertIn("留保だけ", view.priority_scope(group))
