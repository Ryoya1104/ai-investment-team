from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import paper_policy_protocol as protocol
import paper_policy_series as series
from tests.test_paper_policy_forward import (
    book, digest, forward, light_day, make_market, populate, prepare, save_once,
)


class SeriesTest(TestCase):
    def test_best_period_and_fixed_ai_cost_each_time(self):
        entries = [dict(status="compared", left=amount, right=10, ai=70) for amount in (200, 20, 90)]
        result = series.statistics(entries, True)
        self.assertEqual(result["total"], 70)
        self.assertEqual(result["without_each"], [-50, 130, 60])
        self.assertEqual(result["positive"], 2)
        self.assertEqual(result["ai_difference"], 210)
        self.assertEqual(result["minimum_remaining"], -50)
        self.assertIsNone(series.statistics(entries, False)["minimum_remaining"])
        for status in ("no_fills", "identical_fills"):
            entries[1]["status"] = status
            limited = series.statistics(entries, True)
            self.assertEqual(limited["total"], 70)
            self.assertFalse(limited["comparable"])
            self.assertIsNone(limited["minimum_remaining"])

    def test_one_ledger_order_and_fixed_costs(self):
        first = dict(date="2024-01-01", days=["2024-01-02", "2024-01-03"], costs={"fee_bps": 10})
        second = dict(first, date="2024-01-03", days=["2024-01-04", "2024-01-05"])
        series.validate([first, second])
        for pair in ([first], [first, first], [second, first], [first, dict(second, date="2024-01-04")],
                     [first, dict(second, date="2024-01-02")], [first, dict(second, costs={"fee_bps": 5})]):
            with self.assertRaises(ValueError):
                series.validate(pair)

    def test_two_saved_periods_require_both_scores_and_no_omissions(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        args, _, api, prior = prepare(base)
        args.study = []
        args.fee_bps, args.single_yen, args.lead_yen = 10, 30, 100
        api.market = make_market(3, 191, seed=5)
        api.dates = {b.date: i for i,b in enumerate(api.market[light_day.BENCHMARK_CODE])}
        days = list(api.dates)[149:]
        for i in (0, 20):
            day = days[i]
            at = book.moment(day, 22)
            if i:
                calendar = api._get("/markets/calendar", {
                    "from": day, "to": (at+timedelta(days=45)).date().isoformat()})
                item = dict(date=day, sessions=calendar)
                save_once(args.home/"calendar", day, dict(item, checksum=digest(item)), indent=2)
            args.action, args.out, args.sha = "lock", base/str(i), None
            args.sha = forward.run(args, at)["sha"]
            args.receipt = protocol.run(args, at)["receipt"]
            args.study.append((args.out, args.sha, args.receipt))
            if i:
                with patch("paper_policy_scenarios.run", side_effect=AssertionError):
                    with self.assertRaises(ValueError):
                        series.review(args, at)
            populate(args, days[i:i+22], api, prior)
            prior = book.history(args.home, args.start)[-1]
            end = book.moment(days[i+20], 22)
            args.action = "score"
            forward.run(args, end)
            protocol.run(args, end)
        files = {p:p.stat().st_mtime_ns for p in base.rglob("*.json")}
        args.replay_weeks = args.without_recovery = True
        data = series.review(args, end)
        weekly = data["weekly"]
        self.assertIsNone(weekly["without_recovery"])
        self.assertIn("復旧日の検算は保留", series.render(data))
        self.assertEqual(len(weekly["runs"]), 9)
        self.assertEqual(weekly["runs"]["2024-W35"]["missing"], 5)
        self.assertEqual(weekly["calendar"]["weeks"]["2024-W35"]["periods"], 2)
        self.assertIsNone(weekly["ai"]["value"]["single"]["without_best"])
        self.assertIsNone(weekly["calendar"]["replay"]["reversed"])
        self.assertEqual(weekly["ai"]["value"]["single"]["replay"]["weeks"]["2024-W35"]["remaining"], -140)
        summary = series.render(data)
        self.assertIn("記録要確認の開始日", summary)
        self.assertIn("2024-W35　起動なし5", summary)
        self.assertIn("-140.00円", summary)
        self.assertNotIn(args.receipt, summary)
        self.assertNotIn(str(base), summary)
        self.assertEqual(data["sessions"], 40)
        self.assertEqual(data["attention"], [days[1], days[21]])
        self.assertFalse(data["calendar"]["comparable"])
        self.assertEqual(data["ai"]["value"]["single"]["total"], -140)
        self.assertEqual(files, {p:p.stat().st_mtime_ns for p in files})
        with patch.object(args, "study", list(reversed(args.study))), self.assertRaises(ValueError):
            series.review(args, end)
        path, = (args.out/"scenario-score").glob("*.json")
        path.write_text("{}")
        with self.assertRaises(ValueError):
            series.review(args, end)
        self.assertEqual(path.read_text(), "{}")
