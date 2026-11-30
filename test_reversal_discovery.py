import json
import subprocess
import sys
import unittest
from pathlib import Path

from investment_team import demo_analyst, review
from reversal_discovery import discover


class ReversalTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(__file__).with_name("four_routes_case_20251107.json")
        self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def test_four_routes_reach_analysis_with_one_candidate_per_stock(self):
        process = subprocess.run(
            [sys.executable, str(self.path.with_name("reversal_discovery.py")), str(self.path)],
            capture_output=True, check=True, encoding="utf-8",
        )
        result = json.loads(process.stdout)
        routes = {x["code"]: x["discovery_routes"] for x in result["candidates"]}
        self.assertEqual(routes, {
            "7974": ["price_volume", "earnings_growth", "news"],
            "9432": ["earnings_growth", "news"],
            "7203": ["news", "reversal"],
        })
        checks = result["reversal_discovery"]["checks"]
        self.assertEqual([x["status"] for x in checks], ["excluded", "selected", "excluded"])
        toyota = next(x for x in result["candidates"] if x["code"] == "7203")
        self.assertIn("7203-1105-inferred", [x["id"] for x in toyota["evidence"]])
        self.assertEqual(toyota["reference_price"]["yen"], "3139")
        self.assertEqual(len(review(result, demo_analyst)["specialist_reviews"]), 3)

    def test_reversal_can_select_stock_other_routes_did_not_select(self):
        self.data["news_policy"]["categories"] = ["other"]
        result = discover(self.data)
        toyota = next(x for x in result["candidates"] if x["code"] == "7203")
        self.assertEqual(toyota["discovery_routes"], ["reversal"])

    def test_future_low_date_data_produces_insufficient_information(self):
        self.data["universe"][1]["bars"][2]["evidence"]["available_at"] = "2025-11-08T12:00:00+09:00"
        result = discover(self.data)
        self.assertEqual(result["reversal_discovery"]["checks"][1]["status"], "insufficient_data")
        toyota = next(x for x in result["candidates"] if x["code"] == "7203")
        self.assertNotIn("reversal", toyota["discovery_routes"])


if __name__ == "__main__":
    unittest.main()
