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
        for label, _ in monitor.ai_pairs(data["analysis"]):
            self.assertEqual(text.count(label + " "), len(data["weeks"]))
        pair = data["analysis"]["policies"]["switch"]["filtered"]["rule"]
        pair["net_yen"] += 1
        with self.assertRaises(ValueError):
            monitor.check_ai_weeks(data["analysis"], data["weeks"])
        pair["net_yen"] -= 1
        pair["weeks"].popitem()
        with self.assertRaises(ValueError):
            monitor.check_ai_weeks(data["analysis"], data["weeks"])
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

    def test_unresolved_fetch_error_exits_one_before_deadline_and_clears_on_retry(self):
        import io
        from contextlib import redirect_stdout
        from unittest.mock import Mock
        import light_schedule

        day = self.days[1]
        early, retry = book.moment(day, 20, 30), book.moment(day, 21)
        args = self.args
        cli = [arg for k in ("root", "home", "out", "start", "sha", "receipt")
               for arg in ("--"+k, str(getattr(args, k)))]

        def launch(factory, at):
            return light_schedule.job(args.root, factory=factory, clock=lambda: at,
                                      first=at.date(), min_stocks=3)["status"]

        def check(at, expected):
            with patch.object(monitor, "datetime") as clock, redirect_stdout(io.StringIO()) as buf:
                clock.now.return_value = at
                self.assertEqual(monitor.main(cli), expected)
            self.assertNotIn("円", buf.getvalue())
            return buf.getvalue()

        self.assertEqual(launch(Mock(side_effect=OSError), early), "error")
        self.assertIn("取得エラー未復旧", check(early, 1))
        self.assertEqual(monitor.inspect(args, early)["unresolved_errors"], [day])
        self.api.now = retry
        self.assertEqual(launch(lambda: self.api, retry), "ok")
        text = check(retry, 0)
        self.assertNotIn("取得エラー未復旧", text)
        self.assertIn("夜間復旧", text)
        self.assertIn("取得エラー1回", text)
        self.assertIn("確定待ち", text)

    def test_running_fetch_without_error_does_not_raise_early_alert(self):
        at = book.moment(self.days[1], 20, 30)
        logs = [dict(started=at, state="unfinished")]
        with patch("light_health.records", return_value=([], logs)):
            data = monitor.inspect(self.args, at)
        self.assertFalse(data["attention"])
        self.assertEqual(data["unresolved_errors"], [])
        self.assertIn("未完了1回", monitor.render(data))

    def test_answer_gap_context_keeps_calls_and_both_occupied_distinct(self):
        def row(day, lead, single, calls):
            return dict(date=day, account=dict(active=lead), calls=calls, firms={"S01": {}},
                        alternatives={"single": dict(account=dict(active=single))}, trial=None)

        rows = [row("a", True, True, 0), row("b", True, False, 0), row("c", True, True, 2)]
        state = dict(missing_answers=["a", "b", "c"])
        with patch.object(book, "history", return_value=rows):
            details = monitor.answer_context(self.args, state)
            self.assertEqual(details, {"a": dict(reason="both_occupied", calls=0),
                                       "b": dict(reason="not_started", calls=0),
                                       "c": dict(reason="started", calls=2)})
            rows[1]["trial"] = "changed"
            with self.assertRaises(ValueError):
                monitor.answer_context(self.args, state)
            rows.pop(1)
            with self.assertRaises(ValueError):
                monitor.answer_context(self.args, state)

    def test_zero_gap_does_not_hide_offsetting_trades_or_common_unfilled_order(self):
        from paper_policy_ai import summarize
        empty = summarize([])
        self.assertIn("仮注文なし", monitor.ai_week_line("対照", empty))
        common = summarize([("common", "unfilled", None, None)])
        line = monitor.ai_week_line("対照", common)
        self.assertIn("共通仮注文のみ1件", line)
        self.assertIn("未成立 1", line)
        pair = summarize([("lead_only", "closed", 100, "free"),
                          ("control_only", "closed", 100, "free")])
        line = monitor.ai_week_line("対照", pair)
        self.assertIn("+0.00円", line)
        self.assertIn("見送り利益 -100.00", line)
        self.assertIn("追加利益 +100.00", line)
