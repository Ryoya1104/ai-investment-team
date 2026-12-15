import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import Mock

import news_labels as study


class TestNewsLabels(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.args = Path(folder.name), "local", "fixed"
        self.items = {v["task"]["prompt"]: v for v in study.tasks().values()}

    @staticmethod
    def reply(letter):
        text = json.dumps(dict(focus="event", verdict=letter, confidence="low"))
        return dict(model="local", text=text, tokens=3, ms=5)

    def test_rotations_keep_the_release_and_enumeration_fixed(self):
        self.assertEqual(len(self.items), 36)
        self.assertEqual(Counter(v["expected"] for v in self.items.values()),
                         {"recommend": 12, "not_recommend": 12, "insufficient": 12})
        self.assertEqual(len({p.split("</materials>")[0] for p in self.items}), 12)
        for prompt, item in self.items.items():
            self.assertEqual(item["schema"]["properties"]["verdict"]["enum"], ["A", "B", "C"])
            a, b, c = item["order"]
            self.assertIn(f"揃えば{a}、", prompt)
            self.assertIn(f"支持できなければ{b}、", prompt)
            self.assertIn(f"足りなければ{c}を", prompt)
            self.assertNotIn(item["expected"], prompt)

    def test_all_correct_meanings_partial_resume_and_first_calls(self):
        def answer(model, prompt):
            item = self.items[prompt]
            index = {"recommend": 0, "not_recommend": 1, "insufficient": 2}[item["expected"]]
            return self.reply(item["order"][index])

        runner = Mock(side_effect=answer)
        partial = study.run(*self.args, runner, limit=4)
        self.assertEqual((partial["cases"], partial["complete"], partial["stable_matched"]), (12, 1, 1))
        full = study.run(*self.args, runner, limit=36)
        self.assertEqual(full, study.run(*self.args, runner))
        self.assertEqual(runner.call_count, 36)
        self.assertEqual((full["stable"], full["stable_matched"], full["same_symbol"]), (12, 12, 0))
        self.assertEqual((full["ms"], full["tokens"]), (180, 108))
        for row in full["counts"].values():
            self.assertEqual((row["matched"], row["unknown_recommended"]), (12, 0))

    def test_same_letters_are_not_stable_meanings(self):
        result = study.run(*self.args, Mock(return_value=self.reply("A")), limit=36)
        self.assertEqual((result["stable"], result["stable_matched"], result["same_symbol"]), (0, 0, 12))
        self.assertEqual(result["counts"]["ABC"]["unknown_recommended"], 4)
        self.assertEqual(result["counts"]["BCA"]["unknown_recommended"], 0)
        for row in result["counts"].values():
            self.assertEqual(row["matched"], 4)

    def test_invalid_and_interrupted_stay_visible_and_tampering_blocks_calls(self):
        runner = Mock(side_effect=[self.reply("D"), KeyboardInterrupt])
        with self.assertRaises(KeyboardInterrupt):
            study.run(*self.args, runner, limit=2)
        other = Mock(return_value=self.reply("B"))
        result = study.run(*self.args, other, limit=1)
        self.assertEqual([r["status"] for r in result["rows"][:3]], ["invalid", "interrupted", "valid"])
        self.assertEqual((result["valid"], result["started"], result["planned"]), (1, 3, 36))
        path = next((self.args[0] / "plan").glob("*.json"))
        plan = json.loads(path.read_text(encoding="utf-8"))
        plan["verdicts"].reverse()
        path.write_text(json.dumps(plan), encoding="utf-8")
        with self.assertRaises(ValueError):
            study.run(*self.args, other)
        self.assertEqual(other.call_count, 1)
