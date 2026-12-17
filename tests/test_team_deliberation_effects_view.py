from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_deliberation_effects_view as page
import team_deliberation_budget as budget
import team_deliberation_cash as original
import team_monthly_cash as cash
from tests.test_team_deliberation_budget import dataset


def inputs():
    everything = dataset()
    source, chart, extra, market, prices, panels, changes = everything
    args = source, dict(date=source["date"]), chart, market, extra
    first = cash.simulate(*args)
    old = original.simulate(*args, first, prices)
    data = budget.simulate(*everything, old)
    for group in source["packets"].values():
        for label, row in group["rows"].items():
            row["name"] = "<仮の会社"+label+">"
    return source, data, old, changes, panels


class ReportTest(unittest.TestCase):
    def test_aligned_price_and_money(self):
        source, *bundle = inputs()
        page_data = page.render(source, *bundle)
        self.assertIn("6か月", page_data)
        self.assertIn("7か月", page_data)
        self.assertIn("+3.000pt", page_data)
        self.assertIn("-6.000pt", page_data)
        self.assertIn("-9.000pt", page_data)
        self.assertIn("-1,329円", page_data)
        self.assertIn("-4,388円", page_data)
        self.assertIn("全て見送り", page_data)
        self.assertIn("&lt;仮の会社S01&gt;", page_data)
        self.assertNotIn("<仮の会社", page_data)
        self.assertNotIn("<script", page_data)
        for d in source["packets"]:
            self.assertEqual(page_data.count('href="#at-'+d+'"'), 1)
            self.assertEqual(page_data.count('id="at-'+d+'"'), 1)
        bundle[1]["date"] = "modified"
        with self.assertRaises(ValueError):
            page.render(source, *bundle)

    def test_empty_and_entry(self):
        source, *bundle = inputs()
        if_empty = {k: dict(results={"full": dict(measured=dict(months=0))}) for k in page.MODES}
        self.assertIn("対象なし", page.rate_table(if_empty, "measured", "full"))
        self.assertIn("比較できる月がありません", page.amounts(dict(dates=[]), {}))
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"draft.html"
            args = ["--from-month", "2024-04-01", "--as-of", source["date"], "--archive", tmp,
                    "--folder", tmp, "--snapshot", source["date"], "--out", str(path)]
            with patch.object(page, "private_folder"), patch.object(page.test.effects.score.filing, "load",
                              return_value=(None, (source,))), patch.object(budget, "evaluate", return_value=bundle):
                self.assertEqual(page.main(args), 0)
                self.assertIn("4条件", path.read_text(encoding="utf-8"))
                with self.assertRaises(SystemExit):
                    page.main(args)
