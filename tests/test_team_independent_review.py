from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_independent_review as review
from tests.test_team_independent_dialogue import fixture, DAY, runner, trial


def sample(root, claim="T1"):
    cases, prior, notes = fixture(claim)
    samples = {DAY: ({}, dict(cases=cases, prior=prior))}
    checks = dict(daily={DAY: dict(S01=dict(name="<例>"))})
    args = ((root, samples, {}, checks), {DAY: dict(state="complete")}, {DAY: notes})
    batch = trial.from_priority(*args)
    trial.conduct(batch, trial.required(batch[1]), runner)
    return args


class IndependentViewTests(unittest.TestCase):
    def test_replay_and_sections(self):
        with TemporaryDirectory() as path:
            data = sample(Path(path))
            initial = digest(data[1:])
            replay = review.review(*data)
            head, rows = review.sections(replay, *data)
            self.assertEqual(initial, digest(data[1:]))
            self.assertIn("計3問", head)
            self.assertIn("対応する2件", head)
            self.assertIn('href="#d20261102-S01"', head)
            body = rows[DAY]
            self.assertEqual(body.count("<table"), 3)
            self.assertIn('id="d20261102-S01"', body)
            for value in ("当初側の点検", "同文の反復", "当初側の応答", "反証側の再検討", "前年同期の資料不足",
                          "直近7暦日の対象開示なし", "5日前", "終値が25日線以下", "反復は同じで応答後に変化"):
                self.assertIn(value, body)
            self.assertIn("&lt;例&gt;", body)
            self.assertNotIn("<例>", head+body)

    def test_no_claim_or_no_review(self):
        self.assertEqual(review.sections(None, (), {}, None), ("", {}))
        with TemporaryDirectory() as path:
            data = sample(Path(path), "留保")
            head, rows = review.sections(review.review(*data), *data)
            self.assertIn("計0問", head)
            self.assertIn("強気の主張がないため応答なし", rows[DAY])
            self.assertNotIn("反証側の再検討", rows[DAY])

    def test_changed_record(self):
        with TemporaryDirectory() as path:
            data = sample(Path(path))
            replay = review.review(*data)
            modified = deepcopy(replay)
            modified[1][DAY]["rows"]["S01_news"]["見方"]["stable"] = False
            with self.assertRaises(ValueError):
                review.sections(modified, *data)
            data[1][DAY]["state"] = "held"
            with self.assertRaises(ValueError):
                review.sections(replay, *data)
            with patch.object(trial, "conduct", return_value=({}, 1)), self.assertRaises(ValueError):
                review.review(*data)

    def test_different_and_extra_material(self):
        self.assertIn("揺れ", review.change(dict(stable=False)))
        self.assertIn("一致", review.change(dict(stable=True, moved=False)))
        with TemporaryDirectory() as path:
            args = sample(Path(path))
            (root, samples, settings, omitted), records = review.review(*args)
            row = records[DAY]
            row["rounds"]["answer"]["S01_R2"]["応答"] = trial.SUPPORT+"T3"
            body = review.display(samples[DAY][1]["S01_R2"], "S01_R2", row)
            self.assertIn("同じ日足の関連材料", body)
            self.assertIn("25日線は5日前比で上昇", body)
