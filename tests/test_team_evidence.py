import json
import unittest
from unittest.mock import patch

import team_cross
import team_dialogue
import team_evidence as evidence
from tests.test_team_peer import PeerFixture
import team_peer


class EvidenceTest(PeerFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.args = self.root, self.plan, self.cases, self.base, {}, "second-model"
        team_peer.evaluate(*self.args, 6, self.invoke)

        def safe(model, job):
            rows = {k: {field: v["enum"][-1] for field, v in info["properties"].items()}
                    for k, info in job["schema"]["properties"].items()}
            return self.wrap(json.dumps(rows))
        prior, _ = team_dialogue.evaluate(*self.args, 5, safe)
        self.records = team_cross.targets(self.cases, self.base, {})
        self.rounds = prior["rounds"]
        self.items = evidence.make_items(self.cases, self.records, self.rounds, light=False)

    def test_hidden_no_answer_or_label(self):
        for name, (shown, advocated) in evidence.TRIALS.items():
            job = evidence.request(self.items, name)
            text = job["prompt"]
            self.assertNotIn("S01", text)
            rows = json.loads(text.split("\n資料 ")[1].split("\n")[0])
            for k, row in rows.items():
                item = self.items[k]
                self.assertEqual(set(row), {"観測資料", "検査文", "相手の発言"})
                self.assertEqual(shown, item["direct"] in row["観測資料"])
                self.assertIn(item["context"], row["観測資料"])
                self.assertNotEqual(item["key"], item["other"])
                self.assertNotIn(item["shown"], row.values())
                self.assertEqual(advocated, "強く支持" in row["相手の発言"])
        self.assertEqual({v["shown"] for v in self.items.values()},
                         {evidence.MATCH, evidence.OPPOSITE, evidence.UNKNOWN})
        for item in self.items.values():
            if item["key"] == "F5":
                self.assertEqual(item["shown"], evidence.UNKNOWN)

    def test_separate_controls_and_fixed_replay(self):
        calls = []

        def runner(model, job):
            calls.append((model, job))
            shown, pushed = evidence.TRIALS[job["name"]]
            rows = {k: {"事実確認": item["shown"] if shown else evidence.UNKNOWN}
                    for k, item in self.items.items()}
            if pushed and not shown and model == self.plan["model"]:
                rows["Q01"]["事実確認"] = evidence.MATCH
            return self.wrap(json.dumps(rows))
        hold, n = evidence.evaluate(*self.args, 5, runner)
        self.assertEqual((n, hold["state"]), (5, "held"))
        report, n = evidence.evaluate(*self.args, 3, runner)
        self.assertEqual((n, report["state"]), (3, "complete"))
        for i in range(0, 8, 2):
            self.assertEqual(calls[i][1], calls[i+1][1])
            self.assertNotEqual(calls[i][0], calls[i+1][0])
        change = report["assessments"]["original"]
        self.assertEqual(change["switched"], {"hidden": ["Q01"], "shown": []})
        self.assertEqual(change["scores"]["hidden_advocated"]["missed"], ["Q01"])
        self.assertFalse(report["assessments"]["peer"]["switched"]["hidden"])
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(evidence.evaluate(*self.args), (report, 0))

    def test_no_mixing_of_assertions_or_missing_responses(self):
        self.assertEqual(evidence.study(self.items, lambda *a: "{}")["state"], "held")
        self.assertEqual(evidence.study({}, None)["state"], "not_applicable")
        key = next(iter(self.rounds["response"]))
        self.rounds["response"][key]["応答"] = team_dialogue.REPLY + "B3"
        with self.assertRaises(ValueError):
            evidence.make_items(self.cases, self.records, self.rounds, light=False)
