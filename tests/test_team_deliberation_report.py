from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_deliberation_report as view
import team_deliberation_cash as study
from tests.test_team_deliberation_score import fixture
from tests.test_team_monthly_attribution import sample


def data(count):
    source, trials, extra = fixture()
    _, _, chart, market = sample()
    extra["chart"] = digest(chart)
    for d in list(trials)[count:]:
        trials[d]["compared"] = False
    for row in source["packets"].values():
        row["rows"]["S01"]["name"] = "<T & A>"
        row["rows"]["S02"]["name"] = "仮の会社"
    spec = dict(date=source["date"])
    prev = study.cash.simulate(source, spec, chart, market, extra)
    prices = study.score.analyze(source, trials, extra)
    money = study.simulate(source, spec, chart, market, extra, prev, prices)
    return source, money, prices, trials


class ReportTest(unittest.TestCase):
    def test_all_changed_months_and_cash(self):
        source, money, prices, trials = data(7)
        html = view.render(source, money, prices, trials)
        self.assertIn("6か月", html)
        self.assertIn("-6.000pt", html)
        self.assertIn("-4,388円", html)
        self.assertIn("全見送りあり", html)
        self.assertIn("追跡を追加", html)
        self.assertIn("&lt;T &amp; A&gt;", html)
        self.assertNotIn("<T & A>", html)
        for d in trials:
            self.assertEqual(html.count(f'href="#at-{d}"'), 1)
            self.assertEqual(html.count(f'id="at-{d}"'), 1)
        self.assertNotIn("<script", html)

    def test_reduced_and_empty(self):
        few = view.render(*data(1))
        self.assertIn("元の試算と違う対象月", few)
        self.assertIn("対話なし", few)
        self.assertEqual(few.count('href="#at-'), 1)
        empty = view.render(*data(0))
        self.assertIn("主比較の対象月なし", empty)
        self.assertNotIn('href="#at-', empty)
        self.assertNotIn("+0.000pt", empty)

    def test_entry_and_identity(self):
        source, money, prices, trials = data(7)
        with TemporaryDirectory() as tmp:
            target = Path(tmp)/"report.html"
            args = ["--from-month", "2024-04-01", "--as-of", source["date"], "--archive", tmp,
                    "--folder", tmp, "--snapshot", source["date"], "--out", str(target)]
            with patch.object(view, "private_folder"), patch.object(view.score.filing, "load",
                              return_value=(None, (source,))), patch.object(study, "evaluate",
                              return_value=(money, prices, trials)):
                self.assertEqual(view.main(args), 0)
                self.assertIn("応答", target.read_text(encoding="utf-8"))
                with self.assertRaises(SystemExit):
                    view.main(args)
            trials.clear()
            with self.assertRaises(ValueError):
                view.render(source, money, prices, trials)
