from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_priority_view as view
from tests.test_team_budget_review import compute, series
from tests.test_team_priority_score import fixture


DAY = "2026-11-02"


def sample():
    args = fixture()
    source, checks, _, _, results, *_ = args
    rows = checks["daily"][DAY]
    data = dict(cases={}, prior={})
    risks, amounts = {}, {}
    for k, row in rows.items():
        status = row["screen"]["status"]
        row["name"] = f"<{k}>"
        source["packets"][DAY]["rows"][k].update(name=row["name"])
        gate = status == "passed"
        plan = dict(SchDate="2026-12-10", PubDate="2026-10-30")
        row["calendar"] = dict(status="known" if gate else "no_upcoming", as_of="2026-11-01",
                               same_day=1, next=plan if gate else None)
        amount = None
        if gate:
            calc, expected = compute(series(995, 1000))
            row["screen"] = expected
            calc.pop("checksum")
            calc.update(code=row["code"], day=DAY)
            amount = dict(calc, checksum=digest(calc))
        amounts[DAY, k] = amount
        data["cases"][k] = dict(gate=status, signs={"T1": 1, "T3": -1}, missing={})
        data["prior"][k] = {"弱気": {"主な反証": "T3"}, "再応答": {"応答": "仮説維持"}}
        allowed = k in results[DAY]["available"]["lead"]
        risks[k] = dict(注目="T1" if allowed else "T3", 確認="追跡可" if allowed else "要確認")
    results[DAY]["risks"] = risks
    rendered = view.score.calculate(*args)
    bundle = None, {DAY: ({}, data)}, None, checks, source, {}
    return rendered, bundle, results, amounts


class PriorityViewTests(unittest.TestCase):
    def test_complete_page(self):
        page = view.render(*sample())
        for item in ("&lt;S01&gt;", "主な反証と同じ", "仮説維持", "条件をそろえた月",
                     "反復", "統括で選択可", "選べるが留保", "次回予定を確認できず",
                     "当日公表1件は除外", "100株での確認", "2026-10-30公表", "応答ありの追跡＋仮条件",
                     "1勝 0敗", "-10,095円", "289,905円", "+24,888円"):
            self.assertIn(item, page)
        self.assertNotIn("<S01>", page)
        self.assertNotIn("<script", page)
        self.assertEqual(page.count("<polyline"), 2)
        self.assertIn('href="#d20261102"', page)
        self.assertIn('id="d20261102"', page)

    def test_missing_and_tampering(self):
        data = sample()
        for index in range(5):
            report, bundle, results, amounts = deepcopy(data)
            if index == 0:
                results[DAY]["risks"].pop("S01")
                report["decisions"] = digest(results)
            elif index == 1:
                bundle[3]["daily"][DAY]["S02"]["code"] = "99990"
                report["schedule"] = digest(bundle[3])
            elif index == 2:
                amounts[DAY, "S02"]["loss"] = 0
            elif index == 3:
                report["daily"][DAY]["groups"]["single"] = ["S02"]
            else:
                amounts.pop((DAY, "S03"))
            report.pop("checksum")
            report["checksum"] = digest(report)
            with self.assertRaises(ValueError):
                view.render(report, bundle, results, amounts)

    def test_missing_day_and_invalid_publication(self):
        report, bundle, results, amounts = sample()
        with self.assertRaises(ValueError):
            view.chart(report["results"]["full"]["runs"]["forward_5"], ["2026-11-09"])
        item = bundle[3]["daily"][DAY]["S01"]
        item["calendar"]["next"]["PubDate"] = DAY
        with self.assertRaises(ValueError):
            view.calendar(item)
        self.assertIn("翌始値で枠超過", view.market_result(dict(legs={}, skipped={"S01": "opening"})))
        self.assertEqual(view.market_result(dict(legs={}, skipped={})), "—")

    def test_output_new_file_only(self):
        data = sample()
        with (TemporaryDirectory() as folder, patch.object(view.score, "evaluate", return_value=data[:3]),
              patch.object(view.money, "monthly", return_value=data[3]), redirect_stdout(StringIO()),
              redirect_stderr(StringIO())):
            out = Path(folder)/"priority.html"
            argv = ["--as-of", "2026-11-10", "--from-month", "2026-11-01", "--snapshot", "2026-11-12",
                    "--folder", folder, "--archive", folder, "--out", str(out)]
            self.assertEqual(view.main(argv), 0)
            self.assertEqual(out.read_text(encoding="utf-8"), view.render(*data))
            with self.assertRaises(SystemExit):
                view.main(argv)
