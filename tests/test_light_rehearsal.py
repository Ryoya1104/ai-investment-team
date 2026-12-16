import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import light_packet
import light_rehearsal as rehearsal


class RehearsalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        with patch("urllib.request.urlopen") as network:
            cls.records, cls.results = rehearsal.run(Path(root.name))
            network.assert_not_called()

    def row(self, index, key="S01/fundamental"):
        packet = self.records[index][1]
        return light_packet.groups(packet, "team")[key][0], packet["inputs_sha256"]

    def test_fixtures_have_distinct_units_and_reuse_price_facts(self):
        for methods in self.results:
            self.assertEqual({k: v["fixture_groups"] for k, v in methods.items()},
                             {"program": 0, "single": 2, "team": 5})
            for data in methods.values():
                self.assertEqual(len(data["evidence"]), 6)
        a, b = (m["team"]["evidence"] for m in self.results)
        diff = [k for k in a if a[k] != b[k]]
        self.assertEqual(diff, [("S01", "fundamental")])

    def test_replayed_reply_from_another_time_label_or_method_is_rejected(self):
        evening, a = self.row(0)
        night, b = self.row(1)
        reply = rehearsal.reply(evening, "team", a)
        self.assertEqual(rehearsal.check(night, "team", b, reply)[0], "invalid")
        for key in ("label", "role", "model", "cutoff", "method", "input_sha256"):
            changed = dict(reply, **{key: "wrong"})
            self.assertEqual(rehearsal.check(evening, "team", a, changed)[0], "invalid")
        self.assertEqual(rehearsal.check(evening, "team", a, reply)[0], "valid")

    def test_held_unanswered_and_invalid_citations_count_separately(self):
        row, sha = self.row(1)
        held, _ = self.row(1, "S02/fundamental")
        self.assertEqual(rehearsal.check(held, "team", sha, None), ("held", []))
        self.assertEqual(rehearsal.check(row, "team", sha, None), ("unanswered", []))
        good = rehearsal.reply(row, "team", sha)
        self.assertEqual(rehearsal.check(held, "team", sha, good), ("invalid", []))
        for keys in ([], ["F1.op_growth_pct"], ["not-a-key"], ["F1.op_growth_pct"] * 2):
            bad = copy.deepcopy(good)
            bad["answer"]["evidence"] = keys
            self.assertEqual(rehearsal.check(row, "team", sha, bad), ("invalid", []))
