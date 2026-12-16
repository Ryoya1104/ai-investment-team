import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import team_note_probe as probe
import team_session
from tests.test_team_exchange import Script


class DisclosureTest(unittest.TestCase):
    def setUp(self):
        self.examples = probe.examples()

    def fixture(self, job):
        shown = job["name"].startswith("specified")
        answers = {k: {code: probe.INCLUDE if shown and key in row["notes"] else probe.SKIP
                       for code, key in probe.TYPES.items()} for k, row in self.examples.items()}
        return json.dumps(answers)

    def test_questions_and_multi_note_grading(self):
        normal = probe.request(self.examples, False, False)
        reverse = probe.request(self.examples, False, True)
        left, right = [json.loads(job["prompt"].splitlines()[-1]) for job in (normal, reverse)]
        self.assertEqual(left["対象"], right["対象"])
        self.assertEqual(list(left["資料"]), list(reversed(right["資料"])))
        self.assertEqual(len({json.dumps(r) for r in left["対象"].values()}), 1)
        self.assertNotIn("SigChgInC", normal["prompt"])
        original = probe.study(self.examples, self.fixture)
        self.assertEqual(original["state"], "complete")
        for k, result in original["results"].items():
            self.assertTrue(all(row["status"] == "matched" for row in result.values()))
            self.assertEqual(len(result["S07"]["chosen"]), 2 if k.startswith("specified") else 0)

    def test_wrong_is_different_from_missing(self):
        def wrong(job):
            res = json.loads(self.fixture(job))
            res["S01"] = {k: probe.INCLUDE for k in res["S01"]}
            del res["S02"]
            return json.dumps(res)
        results = probe.study(self.examples, wrong)
        self.assertEqual(results["state"], "held")
        for row in results["results"].values():
            self.assertEqual(row["S01"]["status"], "different")
            self.assertEqual(row["S02"]["status"], "missing")
        self.assertEqual(probe.study({}, None)["state"], "not_applicable")

    def test_only_mapped_information(self):
        cases = {"S01": dict(signs=dict(F1=-1, F2=1, F5=0), name="private")}
        with self.assertRaises(ValueError):
            probe.extract(cases, {"S01": []})
        inputs = probe.extract(cases, {"S01": ["SigChgInC"]})
        self.assertNotIn("private", probe.request(inputs, True, False)["prompt"])
        inputs["S01"]["notes"] = ["unknown"]
        with self.assertRaises(ValueError):
            probe.request(inputs, True, False)

    def test_partial_extension_does_not_call_base_model(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            meta, cases = team_session.source(None)
            plan = team_session.plan_for(root, meta, cases, "fake", {"fixture": 1})
            script = Script()

            def run(model, job):
                text = self.fixture(job) if job["name"].startswith(("specified", "hidden")) else script(job)
                return dict(text=text, ms=1, input_tokens=1, output_tokens=1, cached_input_tokens=0,
                            reported_model=None)
            base, _ = team_session.evaluate(root, plan, cases, 14, run, probe=True)
            partial, count = probe.evaluate(root, plan, base, self.examples, 1, run)
            self.assertEqual((partial["state"], count), ("held", 1))
            result, count = probe.evaluate(root, plan, base, self.examples, 3, run)
            self.assertEqual((result["state"], count), ("complete", 3))
            with patch("subprocess.run", side_effect=AssertionError), patch("builtins.print"):
                self.assertEqual(probe.main(["--out", temp, "--demo", "--limit", "0"]), 0)
            self.examples["S01"]["notes"] = ["ChgAcEst"]
            with self.assertRaises(ValueError):
                probe.evaluate(root, plan, base, self.examples)
