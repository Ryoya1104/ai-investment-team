from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import paper_book as book
import paper_weekly as weekly
from tests.test_paper import bars
from tests.test_paper_daily import FIRST, FIRM

DAYS = ["2026-01-08", "2026-01-09", "2026-01-13", "2026-01-14", "2026-01-15"]


def journal(home, prices, orders, *, firms=None):
    series = [replace(b, date=d) for b, d in zip(bars(prices), DAYS)]
    prior = None
    states = {}
    for i, bar in enumerate(series):
        day = bar.date
        labels = firms[i] if firms else {}
        for arm in ("rule", "single", "lead"):
            old = dict(states[arm], next=day) if i else None
            account = book.settle(old, day, series)
            order = None
            if arm in orders[i]:
                order = book.simulated_order(day, account, bar.code, "架空", FIRM["screen"], bar)
            reason = "翌営業日限定の仮指値" if order else "保有枠使用中" if account["active"] else "見送り"
            states[arm] = dict(account=account, order=order, reason=reason)
        prior = book.commit(home, prior, day, DAYS[i+1], at=book.moment(day, 21),
                            **states["lead"], firms=labels, calls=3 if labels else 0,
                            trial="fixture" if labels else None,
                            alternatives={a: states[a] for a in ("rule", "single")})


class PaperWeekTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def test_week_boundary_and_gap_dont_count_the_buy_twice(self):
        journal(self.home, [FIRST, (98, 106, 97, 104), (80, 88, 79, 84)],
                [{"single", "rule"}, set(), set()])
        result = weekly.inspect(self.home, DAYS[0])
        first, second = result["weeks"]
        self.assertAlmostEqual(first["single"]["fees"], 4.9)
        self.assertAlmostEqual(first["single"]["net"], 595.1)
        self.assertAlmostEqual(second["single"]["fees"], 4)
        self.assertAlmostEqual(second["single"]["net"], -2404)
        self.assertEqual(second["single"]["exits"], 1)
        self.assertAlmostEqual(result["lead_minus_single"], 1808.9)
        self.assertAlmostEqual(result["lead_minus_rule"], 1808.9)
        self.assertAlmostEqual(result["net"]["lead"], 0)

    def test_same_day_round_trip_and_unfilled_are_separate(self):
        journal(self.home, [FIRST, (101, 105, 89, 93), (110, 115, 101, 109)],
                [{"lead"}, {"single"}, {"rule"}])
        result = weekly.inspect(self.home, DAYS[0])
        first, second = result["weeks"]
        self.assertAlmostEqual(first["lead"]["net"], -1009.5)
        self.assertAlmostEqual(first["lead"]["fees"], 9.5)
        self.assertEqual(first["lead"]["fills"], 1)
        self.assertEqual(first["lead"]["exits"], 1)
        self.assertEqual(second["single"]["unfilled"], 1)
        self.assertEqual(second["rule"]["pending"], 1)
        self.assertEqual(second["rule"]["unfilled"], 0)

    def test_missing_and_inconsistent_records(self):
        with self.assertRaises(ValueError):
            weekly.inspect(self.home, DAYS[0])
        journal(self.home, [FIRST, (98, 106, 97, 104)], [{"single"}, set()])
        rows = book.history(self.home, DAYS[0])
        rows[1]["alternatives"]["single"]["account"]["buy_fee"] += 1
        with self.assertRaises(ValueError):
            weekly.report(rows)
        (self.home / "journal" / (DAYS[0]+".json")).unlink()
        with self.assertRaises(ValueError):
            weekly.inspect(self.home, DAYS[0])

    def test_inherited_holding_starts_from_common_mark(self):
        journal(self.home, [FIRST, (98, 106, 97, 104), (80, 88, 79, 84)],
                [{"single", "lead", "rule"}, set(), set()])
        rows = book.history(self.home, DAYS[0])
        rows[0].pop("alternatives")
        result = weekly.report(rows)
        self.assertEqual(result["start"], DAYS[1])
        self.assertEqual(result["initial"], 300595.1)
        self.assertEqual(result["net"]["lead"], -2404)
        self.assertEqual(result["lead_minus_single"], 0)
        self.assertEqual(result["weeks"][0]["lead"]["fills"], 0)

    def test_cli_reads_journal_only(self):
        journal(self.home, [FIRST, (88, 112, 70, 106)], [{"lead"}, set()])
        def snapshot():
            return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.home.rglob("*") if p.is_file()}
        before = snapshot()
        with patch("subprocess.run", side_effect=AssertionError), \
                patch("urllib.request.OpenerDirector.open", side_effect=AssertionError), \
                redirect_stdout(StringIO()) as output:
            weekly.main(["--home", str(self.home), "--start", DAYS[0]])
        report = json.loads(output.getvalue())
        self.assertEqual(report["weeks"][0]["lead"]["gap_cancelled"], 1)
        self.assertEqual(snapshot(), before)
