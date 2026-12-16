import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from swing.account import Account
from swing.backtest import BENCHMARK_CODE
from swing.synthetic import make_market
from tests.test_weekly_hypotheses import respond
import weekly_ai_cost
import weekly_ai_paths as paths
import weekly_hypotheses
import weekly_replay


class WeeklyPathTest(unittest.TestCase):
    def test_carry_and_fee_once_even_when_first_week_removed(self):
        days = ["2025-12-26", "2025-12-29", "2025-12-30"]
        selected = Account(1000, list(zip(days, [1100, 900, 1200])))
        control = Account(1000, list(zip(days, [1000, 1000, 1100])))
        row = paths.pair(selected, control, 50)
        self.assertEqual(row["weeks"], {"2025-W52": 100, "2026-W01": 0})
        self.assertEqual(row["net"], 50)
        self.assertAlmostEqual(row["drawdown_delta"], 1 - 850 / 1050)
        result = paths.summarize([row], dict(status="compared", after_yen=50))
        self.assertEqual(result["weeks"]["2025-W52"]["without_yen"], -50)
        self.assertEqual(result["weeks"]["2026-W01"]["without_yen"], 50)
        self.assertEqual(result["worse_drawdown"], 1)
        control.equity.pop()
        with self.assertRaises(ValueError):
            paths.pair(selected, control, 50)

    def test_remove_week_before_taking_median(self):
        rows = [dict(net=n, weeks={"x": a, "y": n-a}, drawdown_delta=0)
                for n, a in [(100, 90), (5, 0), (-5, 50)]]
        result = paths.summarize(rows, dict(status="compared", after_yen=5))
        self.assertEqual(result["weeks"]["x"]["without_yen"], 5)
        self.assertEqual(result["better"], 2)
        self.assertEqual(result["worse"], 1)
        with self.assertRaises(ValueError):
            paths.summarize(rows, dict(status="compared", after_yen=10))
        self.assertIsNone(paths.summarize(rows, dict(status="no_fills", after_yen=None))["weeks"])

    def test_synthetic_replay_matches_original_samples(self):
        market = make_market(n_days=250)
        days = market[BENCHMARK_CODE]
        args = market, days[90].date, days[-1].date
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            weekly_hypotheses.run(folder, "fixture", "v1", respond, limit=5)
            source = weekly_replay.experiment(*args, folder=folder, paths=9)
            expected = weekly_ai_cost.analyze(source, 800)
            with patch("model_calls.collect") as call:
                report = paths.experiment(*args, folder=folder, ai_yen=800, paths=9)
                call.assert_not_called()
            for name in ("base", "mechanical"):
                row = report[name]
                self.assertAlmostEqual(row["after_yen"], expected[name]["after_yen"])
                self.assertEqual(row["better"] + row["worse"] + row["tied"], 9)
            self.assertEqual(report["base"]["status"], "identical_fills")
            self.assertEqual(report["base"]["worse"], 9)
            with patch("weekly_replay.experiment", return_value=dict(source, samples_digest="wrong")):
                with self.assertRaisesRegex(ValueError, "経路"):
                    paths.experiment(*args, folder=folder, ai_yen=0, paths=9)
