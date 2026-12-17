from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_deliberation as trial
import team_deliberation_view as view
from tests.test_team_deliberation import answer, invoke, sample


class TestDeliberationView(unittest.TestCase):
    def setUp(self):
        self.packet, self.record, data = sample()
        self.day = self.packet["date"]
        self.packet["rows"]["S01"]["name"] = "会社<script>"
        self.source = dict(packets={self.day: self.packet}, overlap=[])
        self.loaded = {self.day: trial.sample(self.day, self.packet, self.record, data, "live")}
        self.results = {self.day: trial.study(data, answer)}

    def test_variants(self):
        self.assertIn("9012", view.company(self.packet["rows"]["S01"]))
        self.packet["rows"]["S01"].pop("code")
        body = view.render(self.source, self.loaded, self.results)
        self.assertNotIn("<script>", body)
        self.assertIn("会社&lt;script&gt;", body)
        self.assertIn("3組で安定した変化", body)
        self.assertIn("優先なし", body)
        self.assertIn("Bの再判定", body)
        for key in self.results[self.day]["topics"]["S01"]["論点"].values():
            self.assertTrue(key in body)
        row = self.results[self.day]["rows"]["S01"]
        row["評価"].update(stable_change=False, repeated=True)
        self.assertIn("同文で変動", view.changes(row, "評価"))
        self.assertIn("該当なし", view.changed(self.source, self.results))
        row.update(issues=[])
        self.assertIn("追加の対話なし", view.changes(row, "評価"))

    def test_read_only(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)/"view.html"
            args = ["--input", "test.json", "--folder", tmp, "--out", str(out)]
            plan = Path(tmp), self.loaded, {}
            with patch.object(trial, "inputs", return_value=(*plan, self.source)):
                trial.conduct(*plan, 2, invoke)
                with self.assertRaises(ValueError):
                    view.main(args)
                self.assertFalse(out.exists())
                trial.conduct(*plan, 6, invoke)
                self.assertEqual(view.main(args), 0)
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    view.main(args)
                self.assertEqual(view.render(self.source, self.loaded, self.results), out.read_text(encoding="utf-8"))

    def test_inactive(self):
        data = {self.day: dict(state="not_applicable", initial="no_candidates", rows={})}
        self.assertIn("候補なし", view.render(self.source, self.loaded, data))
