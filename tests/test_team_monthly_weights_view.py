from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_monthly_attribution as attribution
import team_monthly_weights as weights
import team_monthly_weights_view as view
from tests.test_team_monthly_attribution import sample
from tests.test_team_monthly_weights import comparisons


class TestWeightView(unittest.TestCase):
    def setUp(self):
        self.source = sample()[0]
        for packet in self.source["packets"].values():
            for k, row in packet["rows"].items():
                row.update(name="会社<試験>"+k)
        prices, self.money, effects = comparisons()
        self.data = weights.analyze(prices, self.money, effects)

    def test_summary_and_labels(self):
        page = view.render(self.source, self.data, self.money)
        self.assertIn("会社&lt;試験&gt;", page)
        self.assertNotIn("<試験>", page)
        self.assertIn("金額比", page)
        missing = sorted(self.source["packets"])[1]
        self.assertTrue("仮の資金試算だけが可能な月　"+missing in page)
        for scope in self.data["results"]:
            for pair, cases in self.data["results"][scope].items():
                for case in cases:
                    self.assertEqual(page.count(f'id="{scope}-{pair}-{case}"'), 1)
        self.assertIn("比較できる月はありません", view.panel(
            self.source, "full", "lead_shift", "forward_5",
            dict(summary=dict(months=0, excluded=dict(money_only=[], price_only=[]))), {}))

    def test_main_refuses_changed_or_existing(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.html"
            args = ["--folder", tmp, "--from-month", "2024-04-01", "--as-of",
                    self.source["date"], "--out", str(out)]
            with patch.object(attribution, "load", return_value=(Path(tmp), (self.source,), True)), \
                    patch.object(weights, "evaluate", side_effect=ValueError("不一致")):
                with self.assertRaises(ValueError):
                    view.main(args)
                self.assertFalse(out.exists())
            with patch.object(attribution, "load", return_value=(Path(tmp), (self.source,), True)), \
                    patch.object(weights, "evaluate", return_value=(self.data, self.money)) as load:
                self.assertEqual(view.main(args), 0)
                body = out.read_text(encoding="utf-8")
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                    view.main(args)
                self.assertEqual(body, out.read_text(encoding="utf-8"))
                self.assertIn("1か月除く", body)
                load.assert_called_once()
