from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_screen_view as view
from tests.test_team_screen_prices import sample


class TestView(unittest.TestCase):
    def test_offline_main(self):
        fixed, src, original, quotes, days, codes = sample()
        quotes[days[8]].pop(codes[1])
        quotes[days[8]].pop(codes[5])
        spec = dict(date=days[-1], dates=list(src["packets"]))
        fixed = dict(fixed, checksum=digest(fixed))
        original = dict(original, checksum=digest(original))
        outcome = view.prices.collect(fixed, src, original, quotes.__getitem__)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            out = root / "view.html"
            for name, record in (("screen-history", fixed), ("scores", original), ("screen-prices", outcome)):
                view.prices.save_once(root / name, days[-1], record, indent=2)
            args = ["--folder", temp, "--from-month", days[0], "--as-of", days[-1], "--out", str(out)]
            with patch.object(view.screen, "inputs", return_value=(root, spec, src, {})):
                self.assertEqual(view.main(args), 0)
                html = out.read_text(encoding="utf-8")
                self.assertIn("2025-04-13（0日経過）", html)
                self.assertIn("抽選外", html)
                self.assertIn("月初以外", html)
                self.assertIn("1営業日目から", html)
                self.assertIn("5営業日目から", html)
                self.assertIn("5営業日平均", html)
                self.assertEqual(html.count('class="bar"'), 6)
                self.assertNotIn("<script", html)
                with self.assertRaises(SystemExit), patch("sys.stderr"):
                    view.main(args)
                changed = dict(original, orders=True)
                changed.pop("checksum")
                changed.update(checksum=digest(changed))
                with patch.object(view.prices, "checked", side_effect=[fixed, outcome, changed]), \
                        self.assertRaises(ValueError):
                    view.main(args[:-1]+[str(root / "bad.html")])
                self.assertFalse((root/"bad.html").exists())

    def test_empty_period_and_zero(self):
        actual = dict(date="2025-04-09", rows={}, pending={"2025-04-09": dict(available=0, monthly=True)})
        actual["summary"] = view.prices.summarize({}, actual["pending"])
        html = view.render(actual)
        self.assertIn("比較に必要な日数がそろっていません。", html)
        self.assertIn("未測定", html)
        plot = view.chart(dict.fromkeys(["etf", *view.STAGES], 0.0))
        self.assertEqual(plot.count("width:0.000%"), 6)
        self.assertIn('class="down"', view.chart(dict.fromkeys(["etf", *view.STAGES], -0.2)))
