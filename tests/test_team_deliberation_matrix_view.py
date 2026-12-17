from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_deliberation as trial
import team_deliberation_matrix as matrix
import team_deliberation_matrix_view as report
from tests.test_team_deliberation import answer, sample


def sample_group(live=True, blank=False):
    packet, first, data = sample()
    day = packet["date"]
    packet["rows"]["S01"]["name"] = "<会社名>"
    if live:
        packet["rows"]["S01"].pop("code", None)
    if blank:
        data = dict(data, topics={}, rounds={})
    group = {day: trial.sample(day, packet, first, data, "live" if live else "filing")}
    verified = trial.study(data, answer)
    before = {day: dict(verified, date=day)}
    after = {day: dict(state="not_applicable") if blank else
             dict(state="complete", turns={k: r for k, r in verified["turns"].items() if k in matrix.cross.ARMS}, date=day)}
    source = dict(packets={day: packet}, date=day, overlap=[] if live else [day])
    return source, group, matrix.analyze(source, before, after), before


class MatrixViewTest(unittest.TestCase):
    def test_original_and_all_arms(self):
        inputs = sample_group()
        text = report.render(*inputs)
        self.assertIn("事前登録の対象に含めません", text)
        self.assertIn("両方で追跡を解除", text)
        self.assertIn("&lt;会社名&gt;", text)
        self.assertNotIn("<会社名>", text)
        self.assertNotIn("<script", text)
        for title in report.LABELS.values():
            self.assertIn(title, text)
        self.assertIn(trial.TIMING, text)
        self.assertEqual(text.count('id="case-'), 1)
        self.assertEqual(text.count('href="#case-'), 1)
        inputs[0]["packets"][inputs[0]["date"]]["rows"].clear()
        with self.assertRaises(ValueError):
            report.render(*inputs)

    def test_filing_and_no_direct_comparison(self):
        html = report.render(*sample_group(False))
        self.assertIn("月初の事後研究", html)
        self.assertIn("別の検査でも扱った日を除く", html)
        self.assertIn("9012", html)
        empty = report.render(*sample_group(False, True))
        self.assertIn("追加の対話なし", empty)
        self.assertNotIn('id="case-', empty)

    def test_main(self):
        source, packets, checks, earlier = sample_group()
        with TemporaryDirectory() as tmp:
            target = Path(tmp)/"test.html"
            cmd = ["--input", "sample.json", "--folder", tmp, "--out", str(target)]
            with patch.object(report, "private_folder"), \
                    patch.object(trial, "inputs", return_value=(Path(tmp), packets, {}, source)), \
                    patch.object(matrix, "evaluate", return_value=(checks, earlier, {})):
                self.assertEqual(report.main(cmd), 0)
                self.assertIn("注意書き", target.read_text(encoding="utf-8"))
                with self.assertRaises(SystemExit):
                    report.main(cmd)
