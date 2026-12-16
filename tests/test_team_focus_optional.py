from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_focus_optional as optional
import team_focus_trial as trial
from tests.test_team_focus_trial import packets, runner, sample


class TestOptional(unittest.TestCase):
    def test_only_qualification_changes(self):
        data = trial.prepare(*sample())
        for order in trial.ORDERS:
            raw = trial.request(data, order, "separate")
            added = optional.request(data, order)
            self.assertIn(optional.OPTIONAL, added["prompt"])
            self.assertEqual(added["prompt"].replace(optional.OPTIONAL, optional.ORIGINAL), raw["prompt"])
            self.assertEqual(raw["schema"], added["schema"])
            self.assertNotEqual(raw["name"], added["name"])
        bad = trial.prepare(*sample())
        bad["jobs"]["debate"]["prompt"] += optional.ORIGINAL
        with self.assertRaises(ValueError):
            optional.request(bad, "debate")

    def test_conditional_comparison(self):
        data = trial.prepare(*sample())
        initial = data["initial"]
        turns = {m: deepcopy(initial) for m in optional.MODES}
        paths = [("留保", "留保", "T5", "留保"), ("留保", "留保", "B1", "B1"),
                 ("T5", "T5", "T5", "留保"), ("T5", "B1", "留保", "留保")]
        for (a, b), values in zip([(a, b) for a in trial.ACTORS for b in trial.ORDERS], paths, strict=True):
            for m, v in zip(optional.MODES, values, strict=True):
                turns[m][a][b]["S01"]["重視する懸念"] = v
        rows = optional.inspect(data["topics"], turns)
        result = optional.summarize(list(rows.values()))
        self.assertEqual(result["held_pairs"], {"selected_selected": 1, "selected_stayed_held": 1})
        self.assertEqual(result["conditions"]["optional"]["changes"]["重視する懸念"],
                         dict(unstable=1, selected=1, stayed_held=1, dropped=1))
        self.assertEqual(result["conditions"]["separate"]["changes"]["重視する懸念"],
                         dict(unstable=1, selected=2, kept=1))
        self.assertEqual(optional.change("T1", "T1", "B1", "次の確認"), "other")
        self.assertEqual(optional.change("判断保留", "判断保留", "支持を維持", "仮説"), "selected")

    def test_reuse_and_resume(self):
        items = packets()
        with TemporaryDirectory() as temp:
            root = Path(temp)
            data = (root, items, {}, dict(overlap=[min(items)]))
            with patch.object(trial, "inputs", return_value=data):
                trial.conduct(root, items, {}, 16, runner)
                folder, jobs, settings, source = optional.inputs(None)
                args = folder, jobs, settings
                held, n = optional.conduct(*args, 3, runner)
                self.assertEqual((n, held[min(items)]["state"]), (3, "held"))
                with self.assertRaises(ValueError):
                    trial.aggregate(held, [], score=optional.summarize)
                first, n = optional.conduct(*args, 5, runner, min(items))
                self.assertEqual((n, len(first)), (1, 1))
                result, n = optional.conduct(*args, 8, runner)
                self.assertEqual(n, 4)
                self.assertEqual(optional.conduct(*args), (result, 0))
                with patch("builtins.print") as printed:
                    rc = optional.main(["--folder", temp, "--input", "test.json", "--limit", "0"])
                    self.assertEqual(rc, 0)
                    self.assertEqual(sum(c.args[0] == "optional" for c in printed.call_args_list), 2)
                study = trial.aggregate(result, source["overlap"], score=optional.summarize)
                self.assertEqual(study["full"]["companies"], 2)
                self.assertEqual(study["new_dates"]["companies"], 1)
                for maximum in (True, 9, -1):
                    with self.assertRaises(ValueError):
                        optional.conduct(*args, maximum, runner)
                previous = root / min(items) / "focus" / "result" / (min(items)+".json")
                altered = json.loads(previous.read_text(encoding="utf8"))
                altered["state"] = "held"
                previous.write_text(json.dumps(altered), encoding="utf8")
                with self.assertRaises(ValueError):
                    optional.inputs(None)

    def test_reject_earlier_incomplete(self):
        items = packets()
        with TemporaryDirectory() as temp:
            root = Path(temp)
            trial.conduct(root, items, {}, 2, runner)
            with patch.object(trial, "inputs", return_value=(root, items, {}, {})), self.assertRaises(ValueError):
                optional.inputs(None)
            self.assertFalse(any(root.glob("*/optional")))
