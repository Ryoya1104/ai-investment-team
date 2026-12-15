import copy
import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import Mock

import analyst_trial as trial
from evidence_keys import NEWS_EVENTS, comparisons, expand, index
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

    def test_news_controls_only_change_the_exit_shape(self):
        sample = trial.cases("news-events")
        original = trial.cases("references")
        self.assertEqual(set(sample), {"N1", "N2", "N3"})
        for key, pair in sample.items():
            self.assertEqual(pair, original[key])
            fields = index(pair[0])
            before, after = schema(fields), schema(fields, news_events=True)
            before["properties"].pop("exit_hint")
            hint = after["properties"].pop("exit_hint")["properties"]
            self.assertEqual(before, after)
            self.assertEqual(hint["price"], {"type": "null"})
            self.assertEqual(hint["type"], {"enum": ["event"]})
            self.assertEqual(hint["condition"]["enum"], list(NEWS_EVENTS))
            self.assertEqual(hint["evidence"]["minItems"], 1)
            self.assertEqual(hint["evidence"]["items"]["enum"], ["N1.fact", "N1.risk"])
        with self.assertRaises(ValueError):
            schema(index(original["B2"][0]), news_events=True)

    def test_news_ignoring_schema_is_rejected_and_prior_mode_is_unchanged(self):
        task, _ = trial.cases("news-events")["N3"]
        obj = reference_answer(task)
        hint = obj["exit_hint"]
        for condition in NEWS_EVENTS:
            hint["condition"] = condition
            self.assertEqual(trial.evaluate(task, json.dumps(obj), news_events=True), ("recommend", []))
        for change in (dict(type="price"), dict(price=1000), dict(condition="株価が1000円になったとき"),
                       dict(evidence=[]), dict(evidence=["N1.published"]), dict(evidence=["N2.fact"]),
                       dict(other="1000円")):
            bad = dict(obj, exit_hint=dict(hint, **change))
            self.assertTrue(trial.evaluate(task, json.dumps(bad), news_events=True)[1])
        optional = dict(obj, exit_hint=None, verdict="not_recommend")
        self.assertTrue(trial.evaluate(task, json.dumps(optional), news_events=True)[1])
        self.assertEqual(trial.evaluate(task, json.dumps(optional), references=True), ("not_recommend", []))

    def test_untrusted_runner_cannot_skip_the_event_check(self):
        obj = reference_answer(trial.cases("news-events")["N3"][0])
        response = dict(model="test", text=json.dumps(obj), tokens=1, ms=1)
        runner = Mock(return_value=response)
        with tempfile.TemporaryDirectory() as folder:
            result = trial.run(Path(folder), "test", "v1", runner, variant="news-events")
            self.assertEqual((result["started"], result["valid"]), (3, 0))
            self.assertIn("見直し条件", result["rows"][2]["errors"][0])
            self.assertEqual(trial.check(Path(folder), regrade=True), result)
