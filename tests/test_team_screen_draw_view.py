from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_screen_draw_view as view
from tests.test_team_screen_draw import inputs


class TestDrawView(unittest.TestCase):
    def test_report_validates_saved_record(self):
        fixed, report, dates = inputs()
        with TemporaryDirectory() as tmp, patch.object(view.draw.prices, "validated", return_value=(Path(tmp), fixed, report)):
            out = Path(tmp) / "personal.html"
            args = ["--from-month", dates[0], "--as-of", dates[-1], "--folder", tmp, "--out", str(out)]
            view.draw.evaluate(None, save=True)
            self.assertEqual(view.main(args), 0)
            html = out.read_text(encoding="utf-8")
            for text in ("全2日の内訳", "比較から外れた11日", "抽選のあった2日", "5営業日未到来5日",
                         "5社以下1日", "価格の欠測がある5日", "5営業日目から", "構成の標準偏差",
                         "枠ありの平均", "月初以外・両方", *dates):
                self.assertIn(text, html)
            self.assertNotIn("<script", html)
            with self.assertRaises(SystemExit), patch("sys.stderr"):
                view.main(args)
            bad = Path(tmp) / "bad.html"
            with patch.object(view.draw.prices, "checked", return_value={}), self.assertRaises(ValueError):
                view.main(args[:-1]+[str(bad)])
            self.assertFalse(bad.exists())

    def test_no_draws(self):
        skipped = {"2026-04-01": "pending"}
        s = view.draw.summary(list(skipped), {}, skipped)
        data = dict(date="2026-04-01", rows={}, summary=dict.fromkeys(view.draw.prices.SCOPES, s), skipped=skipped)
        page = view.render(data)
        self.assertIn("未測定", page)
        self.assertIn("対象日がありません", page)
        self.assertIn("5営業日未到来1日", page)
