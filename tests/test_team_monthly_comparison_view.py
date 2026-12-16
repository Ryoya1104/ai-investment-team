from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from swing.forward import digest
import team_monthly_comparison as compare
import team_monthly_comparison_view as view
from tests import test_team_monthly_filing_trial as scenario
from tests.test_team_monthly_view import Page


class DisclosureViewTest(unittest.TestCase):
    def setUp(self):
        fixture = scenario.TrialTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.ref = fixture.prepare()
        records, _ = self.ref.conduct(fixture.settings, 48, fixture.answer)
        self.ref.conduct(seal=True)
        self.records, self.source = records, fixture.inputs[0]
        chart = dict(source=digest(self.source), trials=digest(self.ref.reports), horizons={
            str(h): dict(daily={}, not_due={d: 0 for d in fixture.days}) for h in (1, 5, 20)})
        self.data = compare.summarize(self.source, self.ref.enriched, chart, self.ref.reports, records)

    def test_offline_both_sets_and_missing_price_dates(self):
        with patch("subprocess.run", side_effect=AssertionError):
            raw = view.render(self.source, self.ref, self.data, self.records)
        for phrase in ("履歴取得", "当日15時30分", "期間未到来", "日足のみの見方", "決算追加の見方",
                       "通期営業利益の会社予想", "連結範囲の重要な変更", "業績予想修正", "4群を比較できる日はありません"):
            self.assertIn(phrase, raw)
        page = Page()
        page.feed(raw)
        self.assertEqual(len(page.ids), len(set(page.ids)))
        self.assertTrue(all(v.startswith("#") and v[1:] in page.ids for v in page.links))
        self.assertFalse(page.src)
        self.assertFalse(page.elements & {"script", "form", "iframe", "link"})
        altered = deepcopy(self.data)
        altered["answers"] = "other"
        with self.assertRaises(ValueError):
            view.render(self.source, self.ref, altered, self.records)

    def test_measurements_unknown_role_and_no_overwrite(self):
        period = self.data["horizons"]["5"]["comparisons"]["full"]
        values = {k: 1 for k in compare.MEASURES}
        values["filing_lead"] = -2
        values["lead_shift"] = -3
        period.update(days=1, means=values)
        period["skipped"] = {"2026-02-02": {"chart_single": "unanswered"}}
        summary = view.compare_groups(self.data)
        self.assertIn("統括で-3.00ポイント", summary)
        self.assertIn("-2.00%", summary)
        self.assertIn("日足の単独　回答の不足", summary)
        with TemporaryDirectory() as temp, patch("team_monthly_filing_trial.load", side_effect=AssertionError):
            path = Path(temp) / "exists.html"
            path.write_text("keep")
            with self.assertRaises(SystemExit), patch("sys.stderr"):
                view.main(["--from-month", "2026-01-01", "--as-of", "2026-02-02", "--folder", temp,
                           "--snapshot", "2026-12-17", "--archive", temp, "--out", str(path)])
            self.assertEqual(path.read_text(), "keep")
