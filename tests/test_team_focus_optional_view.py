from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_focus_optional_view as view
from tests.test_team_focus_trial import runner
from tests.test_team_focus_trial_view import data


class TestView(unittest.TestCase):
    def test_page_and_prior_replay(self):
        items, source = data()
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "read.html"
            args = ["--folder", temp, "--input", "demo.json", "--out", str(path)]
            with patch.object(view.trial, "inputs", return_value=(root, items, {}, source)), \
                    patch.object(view.trial.chatgpt_research, "infer", side_effect=AssertionError):
                view.trial.conduct(root, items, {}, 16, runner)
                folder, packets, settings, _ = view.study.inputs(None)
                view.study.conduct(folder, packets, settings, 8, runner)
                self.assertEqual(view.main(args), 0)
                html = path.read_text(encoding="utf-8")
                self.assertIn("全対象　延べ2社", html)
                self.assertIn("既出日を除く　延べ1社", html)
                self.assertIn("対象外&amp;会社", html)
                self.assertIn("会社&lt;x&gt;", html)
                self.assertNotIn("会社<x>", html)
                self.assertIn("25日線以下", html)
                self.assertIn("出来高が少ない", html)
                self.assertIn(view.study.OPTIONAL, html)
                self.assertIn(view.study.ORIGINAL, html)
                self.assertIn("同文でも変化", html)
                self.assertEqual(html.count("A 通常順"), 8)
                self.assertNotIn("<script", html)
                with self.assertRaises(SystemExit), patch("sys.stderr"):
                    view.main(args)
                saved = root / min(items) / "optional" / "result" / (min(items)+".json")
                saved.write_text("{}", encoding="utf-8")
                with self.assertRaises(ValueError):
                    view.main(args[:-1]+[str(root/"bad.html")])
                self.assertFalse((root/"bad.html").exists())

    def test_disagreement_survives_even_when_risk_is_the_same(self):
        items, source = data()
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(view.trial, "inputs", return_value=(root, items, {}, source)):
                view.trial.conduct(root, items, {}, 16, runner)
                folder, packets, settings, _ = view.study.inputs(None)
            view.study.conduct(folder, packets, settings, 1, runner)
            with self.assertRaises(ValueError):
                view.study.verify(folder, packets, settings, source)
            view.study.conduct(folder, packets, settings, 8, runner)
            wrong = deepcopy(source)
            del wrong["packets"][min(items)]["rows"]["S01"]
            with self.assertRaises(ValueError):
                view.study.verify(folder, packets, settings, wrong)
            results = view.study.verify(folder, packets, settings, source)
            d = min(items)
            _, payload = packets[d]
            first = results[d]
            first["answers"]["peer"]["debate"]["S01"]["仮説"] = "支持を弱める"
            turns = dict(payload["earlier"], optional=first["answers"])
            first["rows"] = view.study.inspect(payload["topics"], turns)
            html = view.render(packets, results, source, "chart")
            self.assertIn("仮説に変化", html)
            self.assertIn("順で相違・モデルで相違", html)
            self.assertIn("支持を弱める 1", html)

    def test_all_held_on_initial_input(self):
        items, source = data()
        for d, (s, _) in items.items():
            s.update(subjects=view.study.digest({}), initial="held")
            items[d] = s, {}
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(view.trial, "inputs", return_value=(root, items, {}, source)):
                folder, packets, settings, _ = view.study.inputs(None)
            results = view.study.verify(folder, packets, settings, source)
            html = view.render(packets, results, source, "filing")
            self.assertIn("月初の日足と決算", html)
            self.assertIn("延べ0社", html)
            self.assertIn("対象なし", html)
            self.assertNotIn("<article", html)
