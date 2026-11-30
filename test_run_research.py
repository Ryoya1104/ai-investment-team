import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from run_research import run


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.project = Path(__file__).resolve().parent
        self.source = json.loads((self.project / "four_routes_case_20251107.json").read_text(encoding="utf-8"))

    def test_cli_creates_complete_results_and_readable_report(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "run"
            result = subprocess.run(
                [sys.executable, str(self.project / "run_research.py"),
                 str(self.project / "four_routes_case_20251107.json"), str(target), "--scripted-check"],
                capture_output=True, check=True, encoding="utf-8",
            )
            manifest = json.loads(result.stdout)
            self.assertEqual(manifest["status"], "completed")
            self.assertEqual(set(manifest["candidate_codes"]), {"7974", "9432", "7203"})
            report = (target / "report.md").read_text(encoding="utf-8")
            self.assertIn("定型応答による試走", report)
            self.assertIn("反論を受けた再応答", report)
            self.assertEqual(json.loads((target / "input.json").read_text(encoding="utf-8")), self.source)

    def test_model_failure_is_retained_as_failed_not_completed(self):
        def unavailable(*_):
            raise RuntimeError("test failure")

        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "run"
            with self.assertRaises(RuntimeError):
                run(self.source, target, "openai_api", model="fixture", analyst=unavailable)
            manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual((manifest["status"], manifest["stage"]), ("failed", "review"))
            self.assertTrue((target / "candidates.json").exists())
            self.assertFalse((target / "report.md").exists())
            before = (target / "manifest.json").read_bytes()
            with self.assertRaises(FileExistsError):
                run(self.source, target, "scripted_demo")
            self.assertEqual((target / "manifest.json").read_bytes(), before)

    def test_no_candidates_completes_without_calling_any_model(self):
        self.source["price_volume_policy"]["min_price_increase_bps"] = 100000
        self.source["earnings_growth_policy"]["min_revenue_growth_bps"] = 100000
        self.source["news_policy"]["categories"] = ["disabled"]
        self.source["reversal_policy"]["min_rebound_bps"] = 100000
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "run"
            manifest = run(self.source, target, "openai_api", model="fixture",
                           analyst=lambda *_: self.fail("Unexpected model call"))
            self.assertEqual(manifest["status"], "no_candidates")
            self.assertFalse((target / "review.json").exists())


if __name__ == "__main__":
    unittest.main()
