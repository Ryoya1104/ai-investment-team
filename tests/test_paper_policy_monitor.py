from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import paper_policy_monitor as monitor
from tests.test_paper_policy_forward import book, forward, prepare, populate


class MonitorTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.args, self.days, self.api, self.prior = prepare(Path(tmp.name))
        now = book.moment(self.days[0], 22)
        self.args.sha = forward.run(self.args, now)["sha"]
        self.args.fee_bps, self.args.single_yen, self.args.lead_yen = 10, 30, 100
        self.args.receipt = monitor.protocol.run(self.args, now)["receipt"]
        self.end = book.moment(self.days[-2], 22)

    def test_no_profit_or_market_read_while_waiting_or_overdue(self):
        with patch("paper_policy_impacts.review", side_effect=AssertionError), patch(
                "light_study.market", side_effect=AssertionError):
            for now, attention in ((book.moment(self.days[1], 21), False),
                                   (book.moment(self.days[2], 9), True)):
                status = monitor.inspect(self.args, now)
                self.assertEqual(status["attention"], attention)
                self.assertEqual(status["stage"], "waiting")
                self.assertNotIn("analysis", status)
                self.assertNotIn("円", monitor.render(status))
            with patch.object(self.args, "receipt", "bad"), self.assertRaises(ValueError):
                monitor.inspect(self.args, self.end)

    def test_both_scores_required_then_nightly_gaps_survive(self):
        populate(self.args, self.days, self.api, self.prior)
        with patch("paper_policy_impacts.review", side_effect=AssertionError):
            data = monitor.inspect(self.args, self.end)
            self.assertEqual(data["stage"], "awaiting_score")
            self.args.action = "score"
            forward.run(self.args, self.end)
            data = monitor.inspect(self.args, self.end)
            self.assertEqual(data["stage"], "awaiting_scenario_score")
        monitor.protocol.run(self.args, self.end)
        files = {p:p.stat().st_mtime_ns for p in self.args.out.rglob("*.json")}
        data = monitor.inspect(self.args, self.end)
        self.assertEqual(files, {p:p.stat().st_mtime_ns for p in files})
        self.assertEqual(data["stage"], "scored")
        self.assertTrue(data["attention"])
        self.assertEqual(sum(w["missing"] for w in data["weeks"].values()), 20)
        text = monitor.render(data)
        self.assertIn("要確認", text)
        self.assertIn("比較保留", text)
        self.assertIn("-70.00円", text)
        self.assertNotIn(self.args.receipt, text)
        self.assertNotIn(self.args.sha, text)
        self.assertNotIn(str(self.args.home), text)
        path, = (self.args.out/"scenario-score").glob("*.json")
        path.write_text("{}")
        with self.assertRaises(ValueError):
            monitor.inspect(self.args, self.end)
        self.assertEqual(path.read_text(), "{}")

    def test_inflight_is_not_a_missed_start_and_recovery_is_separate(self):
        state = dict(waiting={"day": "2026-01-02"}, runs={
            "2025-12-29": {"state": "recovered"},
            "2025-12-30": {"state": "checked"},
            "2025-12-31": {"state": "unconfirmed"},
            "2026-01-02": {"state": "missing"}})
        self.assertEqual(monitor.weekly(state), {
            "2026-W01": dict(checked=1, recovered=1, unconfirmed=1, missing=0, waiting=1)})

    def test_daily_evidence_keeps_retries_distinct_from_late_recording(self):
        state = dict(waiting={"day": "2026-01-02"}, runs={
            "2025-12-29": dict(state="recovered", incomplete=2, errors=1),
            "2025-12-30": dict(state="checked", incomplete=0, errors=0),
            "2025-12-31": dict(state="unconfirmed", incomplete=0, errors=2),
            "2026-01-01": dict(state="missing", incomplete=0, errors=0),
            "2026-01-02": dict(state="missing", incomplete=0, errors=0)},
            expired=["2025-12-29"], overdue=["2026-01-01"], missing_answers=[], audit_issues=[])
        events = monitor.incidents(state)["2026-W01"]
        self.assertEqual(list(events), ["2025-12-29", "2025-12-31", "2026-01-01"])
        self.assertEqual(events["2025-12-29"]["issues"], ["expired"])
        lines = monitor.incident_lines(events)
        self.assertIn("未完了2回", lines[0])
        self.assertIn("取得エラー1回", lines[0])
        self.assertIn("期限後確定", lines[0])
        self.assertIn("対応未確認", lines[1])
        self.assertIn("起動なし", lines[2])
        state["runs"]["2026-01-02"].update(errors=1, state="unconfirmed")
        self.assertEqual(monitor.incidents(state)["2026-W01"]["2026-01-02"]["state"], "waiting")
