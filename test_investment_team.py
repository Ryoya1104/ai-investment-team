import copy
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from investment_team import OpenAIAnalyst, demo_analyst, review


class ReviewTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).with_name("sample_input.json")
        self.data = json.loads(path.read_text(encoding="utf-8"))

    def test_every_candidate_reaches_supervisor_through_debate(self):
        calls = {}

        def recorder(role, instructions, context, fields):
            calls.setdefault(role, []).append(copy.deepcopy(context))
            return demo_analyst(role, instructions, context, fields)

        report = review(self.data, recorder)
        self.assertEqual(len(calls["trend"]), 2)
        self.assertEqual(len(calls["news"]), 2)
        self.assertEqual(len(report["specialist_reviews"]), 2)
        self.assertEqual(list(calls["bear"][0]["discussion_so_far"]), ["bull"])
        self.assertEqual(
            list(calls["rebuttal"][0]["discussion_so_far"]), ["bull", "bear"]
        )
        final_context = calls["supervisor"][0]
        self.assertEqual(len(final_context["specialist_reviews"]), 2)
        self.assertEqual(
            list(final_context["discussion_so_far"]), ["bull", "bear", "rebuttal"]
        )
        self.assertIn("未実装", final_context["limit_status"])

    def test_future_data_fails_before_any_model_call(self):
        self.data["candidates"][0]["evidence"][0]["available_at"] = "2026-10-06T09:00:00+09:00"
        with self.assertRaisesRegex(ValueError, "判断時刻より後"):
            review(self.data, lambda *_: self.fail("Unexpected model call"))

    def test_invented_evidence_and_candidate_are_rejected(self):
        for role, key, value in (
            ("trend", "evidence_ids", ["B-chart"]),
            ("supervisor", "selected_codes", ["NEW"]),
        ):
            with self.subTest(role=role):
                def analyst(actual_role, instructions, context, fields):
                    answer = demo_analyst(actual_role, instructions, context, fields)
                    if actual_role == role:
                        answer[key] = value
                    return answer

                with self.assertRaises(ValueError):
                    review(self.data, analyst)

    def test_openai_connector_uses_json_schema_and_reads_message(self):
        response = {
            "status": "completed",
            "output": [
                {"type": "reasoning"},
                {"type": "message", "content": [
                    {"type": "output_text", "text": '{"argument":"reply"}'}
                ]},
            ],
        }
        with patch("investment_team.urlopen", return_value=io.StringIO(json.dumps(response))) as send:
            client = OpenAIAnalyst("example-model", "test-placeholder")
            result = client("bull", "compare", {"candidates": []}, {"argument": "string"})
        request = send.call_args.args[0]
        payload = json.loads(request.data)
        self.assertFalse(payload["store"])
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertEqual(result, {"argument": "reply"})


if __name__ == "__main__":
    unittest.main()
