import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from investment_team import demo_analyst, review
from render_review import render
from reversal_discovery import discover


class RenderReviewTests(unittest.TestCase):
    def setUp(self):
        self.project = Path(__file__).resolve().parent
        source = json.loads((self.project / "four_routes_case_20251107.json").read_text(encoding="utf-8"))
        self.report = review(discover(source), demo_analyst)
        self.report["mode"] = "scripted_demo"

    def test_report_shows_routes_individual_views_and_unexecuted_checks(self):
        text = render(self.report)
        for label in (
            "株価・出来高の条件", "下落後の反発条件", "チャート分析・トレンド",
            "チャート分析・高値突破", "チャート分析・反発の持続性",
            "業績・財務分析", "開示・ニュース分析", "強気側の主張",
            "弱気側の反論", "反論を受けた再応答", "定型応答による試走",
            "リスク担当AI", "実行記録なし", "判定の記録なし",
        ):
            self.assertIn(label, text)
        self.assertEqual(text.count("## トヨタ自動車（7203）"), 1)
        self.assertIn("https://www.nintendo.co.jp/ir/pdf/2025/251104.pdf", text)

    def test_missing_specialist_result_is_reported_as_error(self):
        broken = copy.deepcopy(self.report)
        del broken["specialist_reviews"][0]["findings"]["news"]
        with self.assertRaisesRegex(ValueError, "5担当"):
            render(broken)

    def test_cli_renders_same_saved_result_without_model_access(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "report.json"
            target = Path(directory) / "report.md"
            source.write_text(json.dumps(self.report), encoding="utf-8")
            subprocess.run(
                [sys.executable, str(self.project / "render_review.py"), str(source), str(target)],
                capture_output=True, check=True,
            )
            self.assertEqual(target.read_text(encoding="utf-8"), render(self.report))


if __name__ == "__main__":
    unittest.main()
