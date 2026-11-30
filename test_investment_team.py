import copy
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from investment_team import (
    OpenAIAnalyst, demo_analyst, earnings_window_checks, estimated_loss_checks,
    order_amount_checks, review,
)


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


class EarningsWindowTests(unittest.TestCase):
    def setUp(self):
        self.fixture = Path(__file__).with_name("earnings_window_case.json")
        self.data = json.loads(self.fixture.read_text(encoding="utf-8"))

    def test_cli_uses_trading_sessions_and_latest_visible_schedule(self):
        result = subprocess.run(
            [sys.executable, str(self.fixture.with_name("investment_team.py")),
             str(self.fixture), "--check-earnings-window"],
            capture_output=True, check=True, encoding="utf-8",
        )
        report = json.loads(result.stdout)
        self.assertEqual(report["mode"], "earnings_window_only")
        checks = report["earnings_window_checks"]
        self.assertEqual(checks["checked_event_dates"], ["2025-11-07", "2025-11-10", "2025-11-11"])
        self.assertEqual(
            [item["status"] for item in checks["checks"]],
            ["excluded", "pass", "insufficient_data"],
        )
        self.assertEqual(checks["checks"][0]["matching_events"][0]["event_date"], "2025-11-11")
        self.assertEqual(checks["checks"][0]["known_events"][0]["source"], "検証用の架空の開示")
        self.data["as_of"] = "2025-11-07T06:00:00Z"
        first = earnings_window_checks(self.data)["checks"][0]
        self.assertEqual(first["status"], "pass")
        self.assertEqual(first["known_events"][0]["event_date"], "2025-11-14")

    def test_known_announcement_replaces_schedule_for_same_period(self):
        self.data["as_of"] = "2025-11-10T08:00:00+09:00"
        self.data["earnings_window_policy"].update(
            trade_date="2025-11-10", sessions_before=0, sessions_after=1,
        )
        self.data["candidates"][0]["earnings_events"].append({
            "event_id": "FY25-Q2", "kind": "actual", "event_date": "2025-11-07",
            "available_at": "2025-11-07T14:00:00+09:00", "source": "架空の発表実績",
        })
        first = earnings_window_checks(self.data)["checks"][0]
        self.assertEqual(first["status"], "excluded")
        self.assertEqual(len(first["known_events"]), 1)
        self.assertEqual(first["matching_events"][0]["kind"], "actual")

    def test_review_hides_later_updates_and_rejects_blocked_selection(self):
        contexts = {}

        def analyst(role, instructions, context, fields):
            self.assertNotIn("2025-11-07T15:00:00+09:00", json.dumps(context))
            contexts[role] = copy.deepcopy(context)
            result = demo_analyst(role, instructions, context, fields)
            if role == "supervisor":
                result["selected_codes"] = ["DEMO-B"]
            return result

        report = review(self.data, analyst)
        self.assertEqual(contexts["supervisor"]["eligible_codes"], ["DEMO-B"])
        self.assertIn("earnings_window_checks", contexts["risk"])
        self.assertEqual(report["supervisor"]["selected_codes"], ["DEMO-B"])
        self.data["order_size_policy"] = {"order_shares": 100, "max_order_yen": 150000}
        self.data["candidates"][1]["reference_price"] = {
            "yen": "2000", "evidence_id": "B-price",
        }
        with self.assertRaisesRegex(ValueError, "注文額・決算前後"):
            review(self.data, analyst)
        self.assertEqual(contexts["supervisor"]["eligible_codes"], [])


class EstimatedLossTests(unittest.TestCase):
    def setUp(self):
        self.fixture = Path(__file__).with_name("estimated_loss_case.json")
        self.data = json.loads(self.fixture.read_text(encoding="utf-8"))

    def test_cli_replays_upper_limit_exact_match_and_missing_price(self):
        result = subprocess.run(
            [sys.executable, str(self.fixture.with_name("investment_team.py")),
             str(self.fixture), "--check-estimated-loss"],
            capture_output=True, check=True, encoding="utf-8",
        )
        report = json.loads(result.stdout)
        self.assertEqual(report["mode"], "estimated_loss_only")
        checks = report["estimated_loss_checks"]["checks"]
        self.assertEqual(
            [(item["status"], item.get("estimated_loss_yen")) for item in checks],
            [("excluded", "4500"), ("pass", "3000"), ("insufficient_data", None), ("pass", "2400")],
        )
        self.assertEqual(checks[2]["reason"], "missing_reference_price")

    def test_explicit_stop_overrides_width_and_adds_round_trip_cost(self):
        self.data["estimated_loss_policy"]["round_trip_cost_yen"] = 100
        self.data["candidates"][1]["stop_price_yen"] = "970.50"
        checks = estimated_loss_checks(self.data, order_amount_checks(self.data))["checks"]
        self.assertEqual(checks[1]["basis"], "stop_price")
        self.assertEqual(checks[1]["estimated_loss_yen"], "3050.00")
        self.assertEqual(checks[1]["status"], "excluded")
        del self.data["estimated_loss_policy"]["stop_loss_bps"]
        checks = estimated_loss_checks(self.data, order_amount_checks(self.data))["checks"]
        self.assertEqual(checks[0]["reason"], "missing_stop_assumption")

    def test_review_excludes_codes_that_fail_any_active_rule(self):
        contexts = {}
        requested_code = "DEMO-B"

        def analyst(role, instructions, context, fields):
            contexts[role] = context
            answer = demo_analyst(role, instructions, context, fields)
            if role == "supervisor":
                answer["selected_codes"] = [requested_code]
            return answer

        result = review(self.data, analyst)
        self.assertEqual(result["supervisor"]["selected_codes"], ["DEMO-B"])
        self.assertEqual(contexts["supervisor"]["eligible_codes"], ["DEMO-B"])
        self.assertIn("estimated_loss_checks", contexts["risk"])
        for requested_code in ("DEMO-A", "DEMO-C", "DEMO-D"):
            with self.subTest(code=requested_code):
                with self.assertRaisesRegex(ValueError, "注文額・決算前後・想定損失"):
                    review(self.data, analyst)


if __name__ == "__main__":
    unittest.main()
