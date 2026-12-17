from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_statement_check_view as view
from tests.test_team_statement_check import panel, reader


class TestPage(unittest.TestCase):
    def test_statement_evidence_and_no_extra_calls(self):
        questions = panel()
        spec = dict(date="2026-04-02", cutoff="2026-04-03T00:45:00+09:00", horizon=0, sessions=[])
        source = dict(date=spec["date"], report=dict(cutoff=spec["cutoff"],
                      rows={"S01": dict(name="仮の<会社>"), "S02": dict(name="企業B")}))
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            args = ["--input", "inputs.json", "--folder", tmp, "--horizon", "0",
                    "--out", str(root/"result.html")]
            view.check.conduct(root, spec, questions, {}, 20, reader(questions, copy=True))
            with patch.object(view.check, "load", return_value=(root, spec, questions, {}, source)), \
                    patch.object(view.check.chatgpt_research, "infer", side_effect=AssertionError):
                self.assertEqual(view.main(args), 0)
                with self.assertRaises(SystemExit), patch("sys.stderr"):
                    view.main(args)
                contents = (root/"result.html").read_text(encoding="utf-8")
                self.assertEqual(contents.count('class="question" open'), len(questions))
                self.assertNotIn("<script", contents)
                for word in ("仮の&lt;会社&gt;", "Q01", "検査例・誤りあり", "再応答", "資料不足", "直接資料なし"):
                    self.assertIn(word, contents)
                self.assertIn("0 / 40", contents)
                file = root/"statements"/"0"/"discussion"/"result"/(spec["date"]+".json")
                file.write_text("{}", encoding="utf-8")
                with self.assertRaises(ValueError):
                    view.main(args[:-1]+[str(root/"new.html")])
                self.assertFalse((root/"new.html").exists())

    def test_changed_totals_and_order(self):
        data = panel()
        run = reader(data)
        result = view.check.study(data, lambda actor, job: run(actor, job)["text"])
        details = view.collect(data, result)
        self.assertTrue(all(len(v) == 20 for v in details.values()))
        wrong = deepcopy(result)
        wrong["summary"]["solo"]["correct"] -= 1
        with self.assertRaises(ValueError):
            view.collect(data, wrong)
        wrong = deepcopy(result)
        wrong["turns"]["peer"]["reverse"]["solo"]["Q01"]["引用"] = "不正"
        with self.assertRaises(ValueError):
            view.collect(data, wrong)
