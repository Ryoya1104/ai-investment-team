from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_designation_view as view


def data():
    days = ["2026-01-05", "2026-02-02", "2026-03-02"]
    labels = ["S01", "S02"]
    record = dict(date=days[-1], mode="monthly", days={},
                  archive=dict(first="2022-01-01", through=days[-1],
                               pages=[dict(year=2026, entries=1, time="2026-03-03")]))
    daily = {}
    for i, d in enumerate(days):
        status = ("released", "checking", "same_day")[i]
        record["days"][d] = dict(S01=dict(code="00010", name="検査<A>", status=status, history=[]),
                                 S02=dict(code="002A0", name="二&社", status="none", history=[]))
        quotes = dict(S01=i+1, S02=3-i)
        groups = {k: view.team_prices.aggregate(members, quotes, 0.0) for k, members in
                  (("all", labels), ("single", ["S01"]), ("lead", ["S02"]))}
        daily[d] = dict(date=d, first=d, last=d, companies=quotes, groups=groups, benchmark_pct=0.0)
    period = dict(daily=daily, comparisons={})
    for name, dates in (("full", days), ("new_dates", days[1:])):
        period["comparisons"][name] = dict(initial=view.monthly.compare(
            {d: daily[d] for d in dates}, *view.PAIR))
    source = dict(date=days[-1], source="ref", horizons={"5": period}, overlap=[days[0]])
    record["source"] = "ref"
    return record, period, days, source


class TestView(unittest.TestCase):
    def test_filter_uses_whole_days_and_overlap(self):
        record, period, days, _ = data()
        original = deepcopy(record)
        result = view.compare(record, period, [days[0]], view.PAIR)
        self.assertEqual(record, original)
        self.assertEqual(result["full", False]["dates"], days)
        self.assertEqual(result["full", True]["dates"], days[:1])
        self.assertEqual(result["full", True]["means"], dict(single=1, lead=3, etf=0, all=2))
        self.assertEqual(result["new_dates", True]["dates"], [])
        self.assertEqual(result["new_dates", True]["means"], {})
        self.assertEqual(result["new_dates", True]["omitted"], days[1:])
        for key in ("members", "pct", "status"):
            bad = deepcopy(period)
            bad["daily"][days[1]]["groups"]["single"][key] = [] if key == "members" else 12
            with self.assertRaises(ValueError):
                view.compare(record, bad, [], view.PAIR)
        period["comparisons"]["full"]["initial"]["means"]["delta"] = 2
        with self.assertRaises(ValueError):
            view.compare(record, period, [], view.PAIR)

    def test_hold_missing_and_pending(self):
        record, period, days, _ = data()
        record["mode"] = "history"
        daily = period["daily"]
        a, b, c = days
        daily[a]["groups"]["lead"] = view.team_prices.aggregate([], daily[a]["companies"], 0.0)
        daily[b]["companies"]["S02"] = None
        for key in ("all", "lead"):
            group = daily[b]["groups"][key]
            daily[b]["groups"][key] = view.team_prices.aggregate(group["members"], daily[b]["companies"], 0.0)
        del daily[c]
        period["not_due"] = {c: 3}
        period["comparisons"] = dict(initial=view.chart.paired(daily, *view.PAIR))
        verdict = view.compare(record, period, [], view.PAIR)
        self.assertEqual(verdict["full", False]["skipped"], days)
        self.assertEqual(verdict["full", True]["skipped"], [a])
        period["not_due"].clear()
        with self.assertRaises(ValueError):
            view.compare(record, period, [], view.PAIR)

    def test_filing_on_identical_days_only(self):
        record, period, days, _ = data()
        test = {}
        for i, (d, row) in enumerate(period["daily"].items()):
            case = dict(state="complete", initial=dict(rows={k: {"単独": {"評価": "追跡"},
                         "統括": {"評価": "追跡" if i and k == "S01" else "見送り"}}
                         for k in row["companies"]}), test=dict(state="not_applicable"))
            test[d] = view.filing.match(row, case)
        period = dict(daily=test, comparisons={"full": view.filing.compare(test, days)})
        stats = view.compare(record, period, [], view.filing.FOUR)
        self.assertEqual(stats["full", False]["dates"], days[1:])
        self.assertEqual(stats["full", False]["skipped"], days[:1])
        self.assertEqual(stats["full", True]["dates"], [])
        test[days[1]]["groups"]["filing_lead"]["members"] = ["S05"]
        with self.assertRaises(ValueError):
            view.compare(record, period, [], view.filing.FOUR)

    def test_page_and_source_checks(self):
        record, _, days, source = data()
        with TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "history" / (days[-1]+".json")
            out = root / "review.html"
            args = ["--history", str(path), "--archive", temp, "--folder", temp, "--out", str(out)]
            with patch.object(view.direct, "evaluate", return_value=record), \
                    patch.object(view, "read", return_value=dict(source, checksum=digest(source))):
                self.assertEqual(view.main(args), 0)
                html = out.read_text(encoding="utf-8")
                self.assertIn("検査&lt;A&gt;", html)
                self.assertIn("二&amp;社", html)
                self.assertIn("同日のため時刻不明", html)
                self.assertIn("以前の監理は解除済み", html)
                self.assertNotIn("検査<A>", html)
                self.assertNotIn("<script", html)
                self.assertEqual(html.count('href="#2026-'), 2)
                with self.assertRaises(SystemExit), patch("sys.stderr"):
                    view.main(args)
                record["source"] = "different"
                with self.assertRaises(ValueError):
                    view.main(args[:-1]+[str(root/"bad.html")])
                self.assertFalse((root/"bad.html").exists())
