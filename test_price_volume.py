import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

from investment_team import demo_analyst, review
from price_volume import discover


class PriceVolumeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = Path(__file__).with_name("price_volume_case_20251107.json")
        self.data = json.loads(self.fixture.read_text(encoding="utf-8"))

    def test_cli_output_feeds_existing_review(self):
        process = subprocess.run(
            [sys.executable, str(self.fixture.with_name("price_volume.py")), str(self.fixture)],
            capture_output=True, check=True, encoding="utf-8",
        )
        result = json.loads(process.stdout)
        checks = result["price_volume_discovery"]["checks"]
        self.assertEqual(
            [(row["code"], row["status"]) for row in checks],
            [("7974", "selected"), ("7203", "excluded"), ("9432", "excluded")],
        )
        self.assertEqual(checks[0]["volume_ratio"], "2.03")
        self.assertEqual(checks[1]["reasons"], [
            "price_increase_below_minimum", "volume_ratio_below_minimum",
        ])
        self.assertEqual(result["candidates"][0]["reference_price"]["evidence_id"], "N-1106")
        report = review(result, demo_analyst)
        self.assertEqual([row["code"] for row in report["specialist_reviews"]], ["7974"])
        self.assertEqual(report["source_data"]["price_volume_discovery"], result["price_volume_discovery"])

    def test_data_published_after_as_of_never_enters_discovery_or_review(self):
        target = self.data["universe"][0]
        future_bar = copy.deepcopy(target["bars"][1])
        future_bar["evidence"].update(
            id="FUTURE-BAR", available_at="2025-11-07T09:00:00+09:00",
        )
        future_bar["close_yen"] = "1"
        target["bars"].insert(0, future_bar)
        future_evidence = copy.deepcopy(target["evidence"][0])
        future_evidence.update(id="FUTURE-NEWS", available_at="2025-11-08T00:00:00+09:00")
        target["evidence"].append(future_evidence)
        result = discover(self.data)
        self.assertEqual([row["code"] for row in result["candidates"]], ["7974"])
        self.assertNotIn("FUTURE", json.dumps(result))
        del target["bars"][2]
        result = discover(self.data)
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["price_volume_discovery"]["checks"][0]["status"], "insufficient_data")

    def test_zero_trading_volume_does_not_create_a_ratio(self):
        self.data["universe"][0]["bars"][0]["volume"] = 0
        result = discover(self.data)
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["price_volume_discovery"]["checks"][0]["reasons"], ["no_reported_trades"])


if __name__ == "__main__":
    unittest.main()
