from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import team_dialogue
import team_peer
import team_synthesis as review
from tests.test_team_peer import PeerFixture


class SynthesisTest(PeerFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.args = self.root, self.plan, self.cases, self.base, {}, "second-model"
        team_peer.evaluate(*self.args, 6, self.invoke)

        def choose(model, job):
            rows = {k: {field: v["enum"][-1] for field, v in info["properties"].items()}
                    for k, info in job["schema"]["properties"].items()}
            return self.wrap(json.dumps(rows))
        self.prior, _ = team_dialogue.evaluate(*self.args, 5, choose)
        self.material, self.debate = review.packet(self.cases, self.base, {}, self.prior, light=False)

    def test_facts_and_hypotheses_are_fixed_and_priority_hidden(self):
        data, opts = {}, {}
        for name, (include, reverse) in review.TESTS.items():
            job = review.request(self.material, self.debate, name)
            values = json.loads(job["prompt"].split("\n資料 ")[1].split("\n")[0])
            self.assertNotIn("S06", values)
            self.assertNotIn("S02", values)
            for k, row in values.items():
                if include:
                    self.assertEqual(row.pop("追加の議論"), self.debate[k])
            data[name] = values
            opts[name] = job["schema"]["properties"]
            for word in ("単独", "統括の優先", "検査文", "仮条件", "second-model", "最終株価", "リスク", "専門"):
                self.assertNotIn(word, job["prompt"])
            for spec in opts[name].values():
                self.assertEqual(tuple(spec["properties"]), review.QUESTIONS)
                self.assertNotIn("優先", spec)
        for name in review.TESTS:
            self.assertEqual(data[name], self.material)
        for k in self.material:
            for field in review.QUESTIONS:
                def choices(name):
                    return opts[name][k]["properties"][field]["enum"]
                self.assertEqual(choices("facts"), choices("debate"))
                self.assertEqual(choices("facts")[::-1], choices("facts_reversed"))
                self.assertEqual(choices("facts")[::-1], choices("debate_reversed"))

    def test_separate_reordering_from_changes_after_dialogue(self):
        initial = deepcopy(self.base)
        jobs = []

        def runner(model, job):
            jobs.append(job)
            with_debate, reverse = review.TESTS[job["name"]]
            rows = {k: dict(仮説=review.STANCES[int(with_debate)], 重視する懸念="留保",
                            次の確認=row["強気"] if reverse else "留保")
                    for k, row in self.material.items()}
            return self.wrap(json.dumps(rows))
        report, n = review.evaluate(*self.args, 3, runner)
        self.assertEqual((report["state"], n), ("held", 3))
        report, n = review.evaluate(*self.args, 5, runner)
        self.assertEqual((report["state"], n), ("complete", 5))
        self.assertEqual(jobs[::2], jobs[1::2])
        self.assertEqual(self.base, initial)
        for actor in review.MODELS:
            counts = review.counts(report["rows"][actor])
            self.assertEqual(counts["仮説"]["stable_difference"], len(self.material))
            self.assertEqual(counts["次の確認"]["stable_difference"], 0)
            self.assertEqual(counts["次の確認"]["varied_after"], len(self.material))
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(review.evaluate(*self.args), (report, 0))

    def test_missing_cannot_become_abstention(self):
        self.assertEqual(review.study({}, {}, None)["state"], "not_applicable")
        report = review.study(self.material, self.debate, lambda *args: "{}")
        self.assertEqual(report, dict(state="held", stopped_at="original/facts"))
        packet, _ = review.packet(self.cases, self.base, {}, self.prior, light=True)
        self.assertIn("変わらず", packet["S05"]["根拠資料"]["T5"])
