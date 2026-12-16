import json
import unittest

import team_dialogue as dialogue
import team_exchange as ex
import team_peer as peer
from tests.test_team_peer import PeerFixture


class DialogueTest(PeerFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.args = self.root, self.plan, self.cases, self.base, {}, "second-model"
        peer.evaluate(*self.args, 6, self.invoke)
        self.models = []
        self.jobs = {}

    def run_job(self, model, job):
        self.models.append(model)
        self.jobs[job["name"]] = job
        answer = {}
        for name, item in job["schema"]["properties"].items():
            row = answer[name] = {key: spec["enum"][-1] for key, spec in item["properties"].items()}
            if name == "S01_F2" and job["name"] == "after":
                row["影響"] = dialogue.EFFECT[0]
        return dict(text=json.dumps(answer), ms=1, input_tokens=1, output_tokens=1, cached_input_tokens=0,
                    reported_model=model)

    def test_relay_no_leakage_control_and_limit(self):
        result, count = dialogue.evaluate(*self.args, 3, self.run_job)
        self.assertEqual((result["state"], count), ("held", 3))
        result, count = dialogue.evaluate(*self.args, 2, self.run_job)
        self.assertEqual((result["state"], count), ("complete", 2))
        self.assertEqual(self.models, ["first-model", "second-model", "second-model", "first-model", "second-model"])
        for name in ("opponent", "control"):
            self.assertEqual(self.jobs[name]["prompt"], self.jobs["own"]["prompt"])
            self.assertEqual(self.jobs[name]["schema"], self.jobs["own"]["schema"])
        self.assertNotIn("強気側からの応答", self.jobs["opponent"]["prompt"])
        self.assertIn("弱気側の反証", self.jobs["response"]["prompt"])
        self.assertIn("強気側からの応答", self.jobs["after"]["prompt"])
        self.assertNotIn("second-model", self.jobs["after"]["prompt"])
        self.assertEqual(sum(v["revised"] for v in result["differences"].values()), 1)
        self.assertFalse(result["differences"]["S01_F2"]["varied"])
        self.assertEqual(dialogue.evaluate(*self.args), (result, 0))

    def test_finished_dialogue_cannot_reissue_missing_or_changed_records(self):
        dialogue.evaluate(*self.args, 5, self.run_job)
        folder = self.root / "dialogue" / "peer" / "calls" / "after"
        path = folder / (self.plan["date"] + ".json")
        path.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            dialogue.evaluate(*self.args, 5, self.run_job)
        path.unlink()
        with self.assertRaises(ValueError):
            dialogue.evaluate(*self.args, 5, self.run_job)
        self.assertEqual(len(self.models), 5)

    def test_no_claim_no_call(self):
        result = dialogue.discuss({}, {}, lambda *_: self.fail("unexpected model call"))
        self.assertEqual(result["state"], "not_applicable")

    def test_missing_and_unsupported_block_later_turns(self):
        records = {"S01": {"論点": {"F5": "比較可能性"}}}
        for field in (None, "寄与ゼロ"):
            seen = []

            def broken(role, job):
                seen.append(job["name"])
                row = {"関連": "別の論点", "影響": "影響不明", "業績への寄与": field}
                return json.dumps({"S01_F5": row})
            result = dialogue.discuss({}, records, broken)
            self.assertEqual(result["state"], "held")
            self.assertEqual(result["unsupported"], ["S01_F5"] if field else [])
            self.assertEqual(seen, ["own"])

    def test_no_price_rebuttal_to_earnings_or_disclosure(self):
        records = {"S01": {"論点": {"F2": "業績", "F5": "比較"}, "強気": "F3"}}
        cases = {"S01": {"signs": {"F1": 1, "F3": 1, "T3": 1}}}
        job = dialogue.response(cases, records, {}, {})
        fields = job["schema"]["properties"]
        self.assertEqual(fields["S01_F5"]["properties"]["応答"]["enum"],
                         [dialogue.ADMIT, dialogue.RESERVE, dialogue.SEPARATE])
        self.assertIn(dialogue.REPLY + "F1", fields["S01_F2"]["properties"]["応答"]["enum"])
        self.assertNotIn(dialogue.REPLY + "F3", job["prompt"])
        self.assertNotIn(dialogue.REPLY + "T3", job["prompt"])
        self.assertEqual(ex.parsed(job, "{}"), {})
