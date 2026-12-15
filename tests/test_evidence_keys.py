import copy
import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock

import analyst_trial as trial
from evidence_keys import comparisons, expand, index
from local_analyst import schema
from tests.test_news_analyst import answer


def reference_answer(task):
    obj = answer(task)
    obj["evidence"] = ["N1.fact", "N1.published"]
    obj["risks"][0]["evidence"] = ["N1.risk"]
    obj["exit_hint"]["evidence"] = ["N1.fact"]
    return obj


class ReferenceTests(unittest.TestCase):
    def test_same_evidence_disjoint_additional_cases(self):
        base, new, extra = trial.cases(), trial.cases("references"), trial.cases("extra")
        self.assertEqual(base.keys(), new.keys())
        self.assertFalse(set(new).intersection(extra))
        self.assertEqual(len(extra), 7)
        for name, (task, expectation) in new.items():
            old, target = base[name]
            self.assertEqual((task.materials, expectation), (old.materials, target))
            self.assertNotEqual(task.prompt, old.prompt)
            self.assertIn(trial.AS_OF, task.prompt)
            self.assertNotIn("https://", task.prompt)

    def test_calculate_high_comparison_including_tie(self):
        task, _ = trial.cases("references")["B2"]
        self.assertIn("close < prior_high", task.prompt)
        self.assertIn("終値は直近高値を超えていない", task.prompt)
        rising = trial.cases("extra")["B1"][0]
        self.assertIn("close > prior_high", comparisons(rising))
        close = next(m.value for m in task.materials if m.field == "prior_high")
        tied = replace(task, materials=[replace(m, value=close) if m.field == "close" else m
                                       for m in task.materials])
        self.assertIn("close = prior_high", comparisons(tied))
        self.assertIn("超えていない", comparisons(tied))

    def test_exact_citation_and_no_inferred_evidence(self):
        task, _ = trial.cases("references")["N3"]
        obj = reference_answer(task)
        original = copy.deepcopy(obj)
        self.assertEqual(expand(task, obj), answer(task))
        self.assertEqual(obj, original)
        self.assertEqual(trial.evaluate(task, json.dumps(obj), references=True), ("recommend", []))
        obj["evidence"] = ["N1.fact"]
        self.assertEqual(expand(task, obj)["evidence"], [asdict(index(task)["N1.fact"])])
        self.assertTrue(trial.evaluate(task, json.dumps(obj), references=True)[1])
        for bad in (["N1.missing"], ["N9.fact"], [None], [{}], "N1.fact"):
            with self.assertRaises(ValueError):
                expand(task, dict(obj, evidence=bad))

    def test_schema_only_allows_keys_from_that_task(self):
        task, _ = trial.cases("references")["F1"]
        fields = index(task)
        obj = schema(fields)
        self.assertEqual(set(obj["properties"]["evidence"]["items"]["enum"]), set(fields))
        self.assertFalse(any(k.startswith("N") for k in fields))
        with self.assertRaises(ValueError):
            index(replace(task, materials=task.materials * 2))

    def test_mixed_runs_are_rejected_before_model_invocation(self):
        runner = Mock(return_value=dict(model="test", text="{}", tokens=1, ms=1))
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            trial.run(out, "test", "settings", runner, limit=1, variant="references")
            self.assertEqual(trial.check(out)["variant"], "references")
            self.assertEqual(runner.call_args.args[1], trial.cases("references")["T1"][0].prompt)
            for variant in ("original", "extra", "unknown"):
                with self.assertRaises(ValueError):
                    trial.run(out, "test", "settings", runner, limit=1, variant=variant)
            self.assertEqual(runner.call_count, 1)
