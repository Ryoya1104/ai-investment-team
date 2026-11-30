import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

from earnings_growth import discover
from investment_team import demo_analyst, review


class EarningsGrowthTests(unittest.TestCase):
    def setUp(self):
        self.fixture = Path(__file__).with_name("earnings_growth_case_20251107.json")
        self.data = json.loads(self.fixture.read_text(encoding="utf-8"))

    def test_cli_adds_fundamental_only_candidate_and_merges_duplicate(self):
        run = subprocess.run(
            [sys.executable, str(self.fixture.with_name("earnings_growth.py")), str(self.fixture)],
            capture_output=True, check=True, encoding="utf-8",
        )
        result = json.loads(run.stdout)
        candidates = result["candidates"]
        self.assertEqual([row["code"] for row in candidates], ["7974", "9432"])
        self.assertEqual(candidates[0]["discovery_routes"], ["price_volume", "earnings_growth"])
        self.assertEqual(candidates[1]["discovery_routes"], ["earnings_growth"])
        for candidate in candidates:
            ids = [item["id"] for item in candidate["evidence"]]
            self.assertEqual(len(ids), len(set(ids)))
        report = review(result, demo_analyst)
        self.assertEqual(len(report["specialist_reviews"]), 2)

    def test_future_correction_does_not_change_current_selection(self):
        ntt = self.data["universe"][2]
        correction = copy.deepcopy(ntt["earnings_growth"][0])
        correction.update(operating_profit_growth_bps=-999, available_at="2025-11-08T12:00:00+09:00")
        ntt["earnings_growth"].append(correction)
        result = discover(self.data)
        self.assertEqual(result["candidates"][1]["code"], "9432")
        self.assertNotIn("2025-11-08", json.dumps(result))
        correction["available_at"] = "2025-11-07T07:00:00+09:00"
        result = discover(self.data)
        self.assertEqual([row["code"] for row in result["candidates"]], ["7974"])

    def test_good_earnings_can_discover_a_stock_without_price_data(self):
        self.data["universe"][2]["bars"] = []
        result = discover(self.data)
        candidate = result["candidates"][1]
        self.assertEqual(candidate["code"], "9432")
        self.assertNotIn("reference_price", candidate)
        self.assertEqual(candidate["discovery_routes"], ["earnings_growth"])
        self.assertEqual(len(review(result, demo_analyst)["specialist_reviews"]), 2)

    def test_unknown_financial_source_is_rejected(self):
        self.data["universe"][2]["earnings_growth"][0]["evidence_id"] = "UNKNOWN"
        with self.assertRaisesRegex(ValueError, "決算資料"):
            discover(self.data)


if __name__ == "__main__":
    unittest.main()
