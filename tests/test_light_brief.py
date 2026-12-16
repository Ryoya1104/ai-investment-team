import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import light_brief as brief
import light_rehearsal


class BriefTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_identity_correction_and_input_match(self):
        with patch("urllib.request.urlopen") as network:
            old, new = brief.demo(self.root)
            self.assertEqual(brief.latest(self.root, new["packet"]["date"]), new)
            self.assertEqual(brief.estimate(new), {"program": 0, "single": 2, "team": 7})
            self.assertNotEqual(new["input_sha256"], old["input_sha256"])
            self.assertEqual(new["model_calls"], 0)
            answer = brief.fixture(new, "team", "S01")
            check = lambda r: brief.check(new, "team", "S01", r)
            self.assertEqual(check(answer), "valid")
            self.assertEqual(check(None), "unanswered")
            self.assertEqual(check(brief.fixture(old, "team", "S01")), "invalid")
            self.assertEqual(check(brief.fixture(new, "single", "S01")), "invalid")
            self.assertEqual(check(brief.fixture(new, "team", "S02")), "invalid")
            answer["answer"]["risks"] = []
            self.assertEqual(check(answer), "invalid")
            new["news"]["S01"]["materials"][0]["value"] = "altered"
            with self.assertRaises(ValueError):
                brief.estimate(new)
            network.assert_not_called()

    def test_held_and_partial_are_not_calls(self):
        records, _ = light_rehearsal.run(self.root)
        day = records[-1][0]["date"]
        with patch("light_brief.light_news.build") as news:
            import light_history
            from datetime import datetime
            study = light_history.candidates(self.root, day, datetime.fromisoformat(records[-1][0]["reviewed"]))
            news.return_value = dict(entries={c: dict(status="no_recent", events=[])
                                               for c in study["labels"].values()})
            data = brief.latest(self.root, day)
        self.assertEqual(brief.estimate(data)["team"], 5)
        self.assertEqual(brief.check(data, "team", "S01", None), "held")
        self.assertEqual(brief.check(data, "single", "S01", {}), "invalid")
        with self.assertRaises(ValueError):
            brief.task(data["news"]["S01"])
        max((self.root / "packets").rglob("*.json")).write_bytes(b"{}")
        with self.assertRaises((ValueError, KeyError)):
            brief.latest(self.root, day)
