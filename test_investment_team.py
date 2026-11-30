import copy
import io
import json
import subprocess
import sys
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
        self.assertIn("照合していません", final_context["limit_status"])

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

    def test_order_size_gate_reaches_risk_ai_then_supervisor(self):
        self.data["order_size_policy"] = {"order_shares": 100, "max_order_yen": 150000}
        first, second = self.data["candidates"]
        first["reference_price"] = {"yen": "1500", "evidence_id": "A-chart"}
        second["reference_price"] = {"yen": "1500.01", "evidence_id": "B-chart"}
        third = copy.deepcopy(second)
        third["code"] = "DEMO-C"
        third["evidence"][0]["id"] = "C-chart"
        third.pop("reference_price")
        self.data["candidates"].append(third)
        recorded = {}

        def analyst(role, instructions, context, fields):
            recorded[role] = copy.deepcopy(context)
            answer = demo_analyst(role, instructions, context, fields)
            if role == "supervisor":
                answer["selected_codes"] = ["DEMO-A"]
            return answer

        report = review(self.data, analyst)
        checks = report["order_amount_checks"]["checks"]
        self.assertEqual([item["status"] for item in checks], ["pass", "excluded", "insufficient_data"])
        self.assertEqual(list(recorded["risk"]["discussion_so_far"]), ["bull", "bear", "rebuttal"])
        self.assertEqual(recorded["supervisor"]["eligible_codes"], ["DEMO-A"])
        self.assertEqual(recorded["supervisor"]["risk_review"], report["risk_review"])
        self.assertEqual(report["supervisor"]["selected_codes"], ["DEMO-A"])

        for code in ("DEMO-B", "DEMO-C"):
            with self.subTest(code=code):
                def slips_through(role, instructions, context, fields):
                    answer = demo_analyst(role, instructions, context, fields)
                    if role == "supervisor":
                        answer["selected_codes"] = [code]
                    return answer

                with self.assertRaisesRegex(ValueError, "注文額の確認"):
                    review(self.data, slips_through)



    def test_historical_order_amount_cli_replays_without_a_model(self):
        project = Path(__file__).resolve().parent
        result = subprocess.run(
            [
                sys.executable, str(project / "investment_team.py"),
                str(project / "order_risk_case_20251107.json"), "--check-order-amounts",
            ],
            capture_output=True, check=True, encoding="utf-8",
        )
        report = json.loads(result.stdout)
        self.assertEqual(report["mode"], "order_amount_only")
        self.assertFalse(report["synthetic"])
        self.assertEqual(report["as_of"], "2025-11-07T08:00:00+09:00")
        checks = report["order_amount_checks"]["checks"]
        self.assertEqual(
            [(item["code"], item["status"], item["amount_yen"]) for item in checks],
            [("7974", "excluded", "1410500"), ("7203", "excluded", "313900"),
             ("9432", "pass", "15070.00")],
        )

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
