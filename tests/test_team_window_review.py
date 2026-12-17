from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_window_review as view
from tests.test_team_input_windows import fixture


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        location = TemporaryDirectory()
        cls.addClassCleanup(location.cleanup)
        cls.root = Path(location.name)
        cls.paths, _ = fixture(cls.root)
        cls.result = view.windows.inspect(cls.root, cls.paths)

    def test_clock_and_comparison(self):
        page = view.render(self.result)
        for term in ("公表", "受信", "固定した資料", "同じ開示番号で内容に差", "営業増益", "営業減益",
                     "保留継続", "分析への入力に差", "分析への入力は同じ"):
            self.assertIn(term, page)
        self.assertNotIn("<script", page)
        self.assertIn('href="#S01"', page)
        self.assertEqual(page.count("<article"), 2)
        first = self.result["snapshots"][0]
        earlier = view.render(dict(self.result, snapshots=[first], differences=[]))
        self.assertIn("比較前", earlier)
        self.assertNotIn("同じ開示番号で内容に差", earlier)

    def test_reject_disagreement_and_escape(self):
        for k in ("orders", "model_calls", "date", "differences"):
            with self.subTest(key=k), self.assertRaises(ValueError):
                view.render(dict(self.result, **{k: True}))
        changed = deepcopy(self.result)
        changed["snapshots"][-1]["latest"] = True
        for row in changed["snapshots"]:
            row["companies"]["S02"]["name"] = "<test>"
        text = view.render(changed)
        self.assertIn("比較用に復元", text)
        self.assertIn("&lt;test&gt;", text)
        self.assertNotIn("<test>", text)

    def test_absent_and_not_received(self):
        held = dict(releases=dict(status="held", reason="day_unconfirmed"))
        empty = dict(releases=dict(status="no_recent"))
        self.assertIn("当日分未確認", view.publications(held, None))
        self.assertIn("対象開示なし", view.publications(empty, None))
        self.assertIn("受信待ち", view.receipt(dict(daily=dict(status="pending"))))
        with self.assertRaises(ValueError):
            view.time_label("2026-09-01T17:00:00")

    def test_command(self):
        out = self.root/"screen.html"
        args = ["--inputs", *map(str, self.paths), "--out", str(out)]
        with (patch.object(view.windows, "root_dir", return_value=self.root),
              redirect_stderr(StringIO()), redirect_stdout(StringIO())):
            self.assertEqual(view.main(args), 0)
            with self.assertRaises(SystemExit):
                view.main(args)
        self.assertEqual(out.read_text(encoding="utf-8"), view.render(self.result))
