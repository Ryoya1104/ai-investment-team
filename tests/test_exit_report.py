import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path

from exit_report import NAMES, main, render


def sample():
    common = dict(start="2025-01-06", date="2025-03-31", data="a", payouts="b", paths=2, seed=3,
                  path_method="fixed", model_calls=0, costs=dict(slippage_bps=5, fee_yen=0, ai_yen=0),
                  rules=dict(stop_pct=5, take_pct=10, atr_days=14, atr_multiple=2))
    pair = dict(**common, status="complete", stage="paired_retrospective",
                means={k: dict(per_fill=100, holding=4) for k in NAMES})
    budget = dict(**common, stage="budget_retrospective", benchmark=0.02,
                  sizing=dict(capital_yen=300000, risk_fraction=.02, lot=100),
                  accounts={k: dict(missing=0, means=dict(net=-3000, excess=-.03, drawdown=.02,
                                                         fills=1, open=0)) for k in NAMES})
    return pair, budget


class ReportTest(unittest.TestCase):
    def test_distinct_amounts_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(StringIO()):
            paths = [Path(folder, name) for name in ("p.json", "b.json", "result.html")]
            for path, data in zip(paths, sample()):
                path.write_text(json.dumps(data), encoding="utf8")
            args = ["--pair", str(paths[0]), str(paths[1]), "--out", str(paths[2])]
            main(args)
            text = paths[2].read_text(encoding="utf8")
            for value in ("-3,000円", "+100円", "-3.00pt", "平均約定が1件以下", "1306"):
                self.assertIn(value, text)
            with self.assertRaises(FileExistsError):
                main(args)

    def test_mismatch_missing_overlap(self):
        for changes in (dict(data="other"), dict(benchmark=1), dict(paths=20), dict(model_calls=1)):
            pair, budget = sample()
            with self.assertRaises(ValueError):
                render([(pair, dict(budget, **changes))])
        inputs = sample()
        with self.assertRaises(ValueError):
            render([inputs, deepcopy(inputs), deepcopy(inputs)])
        inputs[1]["accounts"]["atr"]["missing"] = 1
        with self.assertRaises(ValueError):
            render([inputs])
