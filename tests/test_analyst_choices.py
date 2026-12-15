import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import analyst_choices as comparison
import grounded_trial as trial


def reply(model, prompt, schema):
    props = schema["properties"]
    choice = {name: prop["enum"][0] for name, prop in props.items()}
    return dict(model=model, text=json.dumps(choice), tokens=1, ms=2)


class TestChoiceComparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "base"
        self.out = Path(tmp.name) / "arms"
        self.shapes = {v["task"]["prompt"]: v["schema"] for v in trial.problems().values()}
        self.runner = Mock(side_effect=reply)
        self.execute = ("local", "fixture", self.runner)

    def prepare(self, limit=13):
        def baseline(model, prompt):
            result = reply(model, prompt, self.shapes[prompt])
            # T1 では改善、T2 では悪化する独立した対照。
            return dict(result, text=result["text"].replace('"recommend"', '"not_recommend"'))

        trial.run(self.base, "local", "fixture", baseline, limit=limit)

    def test_only_format_and_symbol_changes(self):
        for item in trial.problems().values():
            opts = {k: comparison.variant(item, k) for k in comparison.ARMS}
            self.assertEqual(opts["first"]["task"], item["task"])
            self.assertEqual(opts["symbols"]["task"], opts["both"]["task"])
            self.assertEqual(opts["symbols"]["task"]["prompt"].split("</materials>")[0],
                             item["task"]["prompt"].split("</materials>")[0])
            for k, p in opts.items():
                first, symbols = comparison.ARMS[k]
                fields = p["schema"]["properties"]
                self.assertEqual(next(iter(fields)), "verdict" if first else "focus")
                self.assertEqual(list(fields), p["schema"]["required"])
                self.assertEqual(fields["focus"], item["schema"]["properties"]["focus"])
                self.assertEqual(fields["verdict"]["enum"], ["A", "B", "C"] if symbols else list(comparison.CODES))

    def test_budget_spans_arms_and_baseline_and_completed_calls_are_reused(self):
        self.prepare()
        result = comparison.compare(self.base, self.out, execution=self.execute, limit=14)
        self.assertEqual([r["started"] for r in result["arms"].values()], [13, 13, 1, 0])
        self.assertEqual(self.runner.call_count, 14)
        full = comparison.compare(self.base, self.out, execution=self.execute, limit=40)
        self.assertEqual(full, comparison.compare(self.base, self.out))
        self.assertEqual(full, comparison.compare(self.base, self.out, execution=self.execute))
        self.assertEqual(self.runner.call_count, 39)
        for arm in comparison.ARMS:
            group = full["arms"][arm]
            self.assertEqual((group["valid"], group["changed"], group["gained"], group["lost"]), (13, 13, 4, 8))
            self.assertEqual(group["counts"], {"recommend": 13})
            self.assertEqual(group["tokens"], 13)

    def test_incomplete_control_and_execution_mismatch_stop_before_calls(self):
        self.prepare(12)
        with self.assertRaises(ValueError):
            comparison.compare(self.base, self.out, execution=self.execute)
        self.prepare()
        for model, version in (("other", "fixture"), ("local", "changed")):
            with self.assertRaises(ValueError):
                comparison.compare(self.base, self.out, execution=(model, version, self.runner))
        self.runner.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_invalid_order_and_interruption_do_not_count_as_changed(self):
        self.prepare()
        wrong = dict(model="local", text='{"focus":"level","verdict":"recommend","confidence":"mid"}',
                     tokens=5, ms=6)
        self.runner.side_effect = [wrong, KeyboardInterrupt]
        with self.assertRaises(KeyboardInterrupt):
            comparison.compare(self.base, self.out, execution=self.execute, limit=3)
        self.runner.side_effect = reply
        data = comparison.compare(self.base, self.out, execution=self.execute, limit=1)["arms"]["first"]
        self.assertEqual([r["status"] for r in data["rows"][:3]], ["invalid", "interrupted", "valid"])
        self.assertEqual((data["started"], data["changed"], data["planned"]), (3, 1, 13))
        self.assertEqual(self.runner.call_count, 3)

    def test_changed_last_arm_blocks_resuming_first_arm(self):
        self.prepare()
        comparison.compare(self.base, self.out, execution=self.execute)
        plan_path = next((self.out / "both" / "plan").glob("*.json"))
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        plan["baseline"] = "replaced"
        plan_path.write_text(json.dumps(plan), encoding="utf-8")
        for execution in (None, self.execute):
            with self.assertRaises(ValueError):
                comparison.compare(self.base, self.out, execution=execution)
        self.assertEqual(self.runner.call_count, 1)
