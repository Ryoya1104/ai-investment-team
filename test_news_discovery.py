import copy
import json
import unittest
from pathlib import Path

from investment_team import demo_analyst, review
from news_discovery import discover


class NewsDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path(__file__).with_name("news_case_20251107.json").read_text(encoding="utf-8"))

    def test_news_adds_toyota_and_preserves_all_routes_once(self):
        result = discover(self.data)
        rows = {item["code"]: item for item in result["candidates"]}
        self.assertEqual(set(rows), {"7974", "9432", "7203"})
        self.assertEqual(rows["7974"]["discovery_routes"], ["price_volume", "earnings_growth", "news"])
        self.assertEqual(rows["7203"]["discovery_routes"], ["news"])
        self.assertEqual(len(review(result, demo_analyst)["specialist_reviews"]), 3)

    def test_visible_retraction_replaces_old_event_and_future_retraction_is_hidden(self):
        toyota = self.data["universe"][1]
        correction = copy.deepcopy(toyota["news_events"][0])
        correction.update(available_at="2025-11-08T00:00:00+09:00", retracted=True)
        source = copy.deepcopy(toyota["evidence"][1])
        source.update(id="T-WITHDRAWAL", available_at=correction["available_at"], text="架空の取り下げ")
        correction["evidence_id"] = source["id"]
        toyota["evidence"].append(source)
        toyota["news_events"].append(correction)
        result = discover(self.data)
        self.assertEqual(len(result["candidates"]), 3)
        self.assertNotIn("T-WITHDRAWAL", json.dumps(result))
        correction["available_at"] = source["available_at"] = "2025-11-07T07:00:00+09:00"
        result = discover(self.data)
        self.assertNotIn("7203", [item["code"] for item in result["candidates"]])
        self.assertEqual(result["news_discovery"]["checks"][1]["excluded_events"][0]["reason"], "retracted")

    def test_repost_retains_one_event_and_uses_original_publication_age(self):
        toyota = self.data["universe"][1]
        repost = copy.deepcopy(toyota["news_events"][0])
        repost.update(available_at="2025-11-07T07:00:00+09:00", evidence_id="T-REPOST")
        source = copy.deepcopy(toyota["evidence"][1])
        source.update(id="T-REPOST", available_at=repost["available_at"])
        toyota["evidence"].append(source)
        toyota["news_events"].append(repost)
        result = discover(self.data)
        item = next(x for x in result["candidates"] if x["code"] == "7203")
        ids = [x["id"] for x in item["evidence"]]
        self.assertNotIn("T-NEWS", ids)
        self.assertIn("T-REPOST", ids)
        self.assertEqual(len(result["news_discovery"]["checks"][1]["matching_events"]), 1)
        self.data["news_policy"]["max_age_days"] = 1
        result = discover(self.data)
        self.assertEqual(result["news_discovery"]["checks"][1]["status"], "excluded")


if __name__ == "__main__":
    unittest.main()
