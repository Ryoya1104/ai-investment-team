from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from swing.forward import digest
import team_lead_review as chief
from tests.test_team_rebuttal import run, sources


def sample():
    start, later, topics, rounds = sources()
    items = chief.debate.prepare(start, later, topics, rounds)
    report, _ = run(items)
    old = {"S01": {key: dict(entry="未選択", before=True, after=False, response=rounds["response"]["S01_"+key]["応答"])
                   for key in topics["S01"]["論点"]}}
    rows = chief.brief.build_day(dict(horizon=5), report, old)
    record = dict(rows=rows, source=digest(report))
    return chief.prepare(record, report, {"S01": ["SigChgInC"]})


class LeadTest(unittest.TestCase):
    def setUp(self):
        self.rows = sample()
        self.reply = {"S01": dict(仮説="判断保留", 次に重視="F5", 選択理由=chief.REASONS[3],
                                    **self.rows["S01"]["expected"])}

    def test_correct_link_does_not_disclose_key_or_grades(self):
        for rev in (False, True):
            jobs = {k: chief.request(self.rows, k, rev) for k in chief.MODES}
            self.assertEqual(jobs["repeat"]["prompt"], jobs["discussion"]["prompt"])
            for k, job in jobs.items():
                prompt = job["prompt"]
                self.assertIn("連結範囲の重要な変更", prompt)
                self.assertNotIn("expected", prompt)
                self.assertNotIn("確認を保留", prompt)
                self.assertNotIn("非公開", prompt)
                self.assertEqual("照合済みの資料番号" in prompt, k == "checked")
                self.assertEqual("当時の対話" in prompt, k != "observations")
            self.assertNotIn("F5", self.rows["S01"]["links"])
            self.assertNotIn("F1", self.rows["S01"]["links"])

    def test_preference_change_is_not_a_factual_error(self):
        def answer(actor, job):
            response = deepcopy(self.reply)
            if job["name"].startswith("checked"):
                response["S01"].update(仮説="支持を維持", 次に重視="T2", 選択理由=chief.REASONS[2])
            elif job["name"].startswith("discussion"):
                response["S01"].update(F5=chief.debate.UP, 選択理由=chief.REASONS[0])
            return json.dumps(response)
        result = chief.review(self.rows, answer)
        self.assertEqual(result["state"], "complete")
        report = result["stats"]
        self.assertEqual(report["discussion"]["unsupported"], 4)
        self.assertEqual(report["discussion"]["reason_mismatch"], 4)
        self.assertEqual(report["checked"]["correct"], 20)
        self.assertEqual(report["checked"]["reason_mismatch"], 0)
        change = result["differences"]["discussion_checked"]
        self.assertEqual((change["仮説"], change["次に重視"], change["fixed"], change["broken"]), (4, 4, 4, 0))
        self.assertEqual(chief.review(self.rows, lambda *_: "{}")["state"], "held")

    def test_reuse_both_actors_and_altered_input(self):
        def run(model, job):
            return dict(text=json.dumps(self.reply), ms=1, input_tokens=10, output_tokens=3,
                        cached_input_tokens=0, reported_model=model)
        day = "2026-04-06"
        spec = dict(date=day, models=list(chief.run.history.MODELS), subjects=digest(self.rows), sessions=[])
        packets = {day: (spec, self.rows)}
        with TemporaryDirectory() as out:
            folder = Path(out)
            partial, n = chief.conduct(folder, packets, {}, 5, run)
            self.assertEqual((n, partial[day]["state"]), (5, "held"))
            result, n = chief.conduct(folder, packets, {}, 16, run)
            self.assertEqual((n, result[day]["state"]), (11, "complete"))
            self.assertEqual(chief.conduct(folder, packets, {}), (result, 0))
            spec["subjects"] = "other"
            with self.assertRaises(ValueError):
                chief.conduct(folder, packets, {}, 1, run)
