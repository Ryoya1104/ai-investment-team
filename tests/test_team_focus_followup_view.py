from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_focus_followup_view as view
from tests.test_team_focus_followup import fixture


def report():
    packets, answers, source, trace, quality = fixture()
    company = source["packets"]["2026-04-01"]["rows"]["S01"]
    company.update(name="テスト<会社>", research=dict(signals={"T1": 1}))
    quality["daily"]["2026-04-01"]["S01"]["issues"]["B1"].update(response="別の課題", effect="中立")
    quality["source"] = view.follow.digest(source)
    trace["quality"] = view.follow.digest(quality)
    return view.follow.combine(packets, answers, source, trace, quality), source


class TestView(unittest.TestCase):
    def test_personal_report_and_new_file(self):
        data, source = report()
        with TemporaryDirectory() as temp, patch.object(view.follow, "evaluate", return_value=(data, source)):
            path = Path(temp)/"watch.html"
            args = ["--from-month", "2026-04-01", "--as-of", "2026-04-06", "--folder", temp, "--out", str(path)]
            self.assertEqual(view.main(args), 0)
            text = path.read_text(encoding="utf-8")
            for value in ("テスト&lt;会社&gt;", "25日線以下", "高値更新か", "次の確認にも残らず",
                          "反対の方向を経て再発", "未到来（5営業日経過）", "A 通常順", "B 逆順"):
                self.assertIn(value, text)
            self.assertNotIn("テスト<会社>", text)
            self.assertNotIn("<script", text)
            self.assertEqual(text.count("<article"), 1)
            with self.assertRaises(SystemExit), patch("sys.stderr"):
                view.main(args)
            data["items"][0]["code"] = "99990"
            with self.assertRaises(ValueError):
                view.render(data, source)

    def test_no_drops_and_publication_states(self):
        data, source = report()
        item = data["items"][0]
        item["key"] = "F5"
        item["observations"]["5"] = dict(state="filing_read_notes", detail=dict(status="read_notes"),
                                         last="2026-04-06")
        self.assertIn("注記の本文が必要", view.outcome(item, "5"))
        item["observations"]["5"] = dict(state="filing_unpublished", detail=dict(status="unpublished"),
                                         last="2026-04-06")
        self.assertIn("対象開示なし", view.outcome(item, "5"))
        data["items"] = []
        for name in data["summary"]:
            data["summary"][name] = {m: view.follow.summary([], ["1", "5", "20"], m) for m in view.follow.MODES}
        self.assertIn("留保に変わった論点はありません", view.render(data, source))
