import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from swing.backtest import BENCHMARK_CODE
from swing.synthetic import make_market
from tests.test_weekly_hypotheses import respond
from weekly_ai_cost import analyze, main
from weekly_hypotheses import run
from weekly_replay import experiment


class AiCostTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        market = make_market(n_days=250)
        bench = market[BENCHMARK_CODE]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            run(folder, "fixture", "v1", respond, limit=5)
            cls.source = experiment(market, bench[90].date, bench[-1].date, folder=folder, paths=9)

    def test_use_paired_delta_not_account_medians(self):
        before = deepcopy(self.source)
        result = analyze(self.source, 100)
        paired = self.source["versus_mechanical"]["delta"]
        accounts = self.source["accounts"]
        self.assertNotAlmostEqual(paired, accounts["selected"]["profit"] - accounts["mechanical"]["profit"])
        self.assertAlmostEqual(result["mechanical"]["after_yen"], paired - 100)
        self.assertEqual(result["base"]["status"], "identical_fills")
        self.assertEqual(result["base"]["after_yen"], -100)
        self.assertIsNone(result["joint_break_even_yen"])
        self.assertEqual(before, self.source)

    def test_binding_control_and_no_fills(self):
        doc = deepcopy(self.source)
        for key, diff, gap in (("base", doc["accounts"]["selected"]["comparison"], 80),
                               ("mechanical", doc["versus_mechanical"], 120)):
            doc["selected_changes"][key]["fills"]["paths"] = 9
            diff.update(status="hold", delta=gap, better=9, worse=0, tied=0)
        result = analyze(doc, 95)
        self.assertEqual(result["joint_break_even_yen"], 80)
        self.assertEqual(result["base"]["after_yen"], -15)
        self.assertEqual(result["mechanical"]["after_yen"], 25)
        doc["versus_mechanical"] = dict(status="no_fills", missing=1)
        doc["accounts"]["mechanical"]["profit"] = None
        result = analyze(doc, 5)
        self.assertIsNone(result["mechanical"]["after_yen"])
        self.assertIsNone(result["joint_break_even_yen"])

    def test_invalid_cost_and_inconsistent_counts(self):
        for cost in (-1, float("inf"), float("nan"), True):
            with self.assertRaises(ValueError):
                analyze(self.source, cost)
        for field in ("paths", "model_calls", "reused"):
            with self.assertRaises(ValueError):
                analyze(dict(self.source, **{field: 1}), 0)
        bad = deepcopy(self.source)
        bad["selected_changes"]["mechanical"]["fills"]["paths"] = 10
        with self.assertRaises(ValueError):
            analyze(bad, 0)

    def test_read_only_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "replay.json"
            path.write_text(json.dumps(self.source), encoding="utf-8")
            old = path.stat().st_mtime_ns
            with redirect_stdout(StringIO()) as output, patch("model_calls.collect") as calls:
                main([str(path), "--ai-yen", "40"])
                calls.assert_not_called()
            self.assertEqual(json.loads(output.getvalue()), analyze(self.source, 40))
            self.assertEqual(path.stat().st_mtime_ns, old)
            self.assertEqual(list(Path(tmp).iterdir()), [path])
