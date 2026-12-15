from contextlib import redirect_stdout
import hashlib
import io
import json
import tempfile
import unittest
from datetime import timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import earnings_forward as study
from swing.backtest import BENCHMARK_CODE
from tests import test_forward_intake as example


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class EarningsForwardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        f = self.f = example.IntakeTest()
        f.seed = 2
        f.setUp()
        self.addCleanup(f.doCleanups)
        calendar = f.root / "calendar.json"
        calendar.write_text(json.dumps(f.cal), encoding="utf-8")
        self.args = SimpleNamespace(trial=f.root, history=f.root, scope=folder / "scope.json",
                                    plan_sha=sha(next((f.root / "protocol").glob("*.json"))),
                                    calendar_sha=sha(calendar), out=folder / "supplement",
                                    lock_sha=None, releases=folder / "initial.json", source=[])
        self.scope = {c: dict(period_end=f.days[84], months=3) for c in f.base if c != BENCHMARK_CODE}
        self.rows = []
        for i, (code, item) in enumerate(self.scope.items()):
            doc = folder / f"release-{i}.txt"
            doc.write_text(f"fixture-{code}", encoding="utf-8")
            self.args.source.append(doc)
            self.rows.append(dict(code=code, **item, version="initial", published=f.at(89).isoformat(),
                                  sha256=sha(doc), source="https://example.org/" + code, section="summary",
                                  sales=200, prior_sales=170, op=20, prior_op=10, parent_million=5-i*5,
                                  metric="operating_profit"))
        self.args.scope.write_text(json.dumps(self.scope), encoding="utf-8")
        self.args.releases.write_text(json.dumps(self.rows), encoding="utf-8")
        paths = patch("earnings_forward.PATHS", 3)
        paths.start()
        self.addCleanup(paths.stop)

    def invoke(self, action, now=None):
        self.args.action = action
        def snapshot():
            return {p: (p.stat().st_mtime_ns, sha(p)) for p in self.f.root.rglob("*") if p.is_file()}

        before = snapshot()
        try:
            with patch("trial_feed.fetch") as fetch, patch("model_calls.collect") as calls:
                result = study.run(self.args, now or self.f.start)
                fetch.assert_not_called()
                calls.assert_not_called()
                return result
        finally:
            self.assertEqual(before, snapshot())

    def lock(self):
        self.args.lock_sha = self.invoke("lock")["sha256"]

    def selection(self, rows):
        return study.selections(self.scope, rows, self.f.days[85:], self.args.source, self.f.end)

    def test_lock_and_check_scope_timing_and_code(self):
        with self.assertRaisesRegex(ValueError, "寄り付き"):
            self.invoke("lock", self.f.at(85).replace(hour=9))
        with patch.object(self.args, "out", self.f.root / "tmp"):
            with self.assertRaisesRegex(ValueError, "出力先"):
                self.invoke("lock")
        self.lock()
        with self.assertRaises(ValueError):
            self.lock()
        self.assertEqual(self.invoke("check")["expected"], 0)
        with patch.object(self.args, "lock_sha", "0"*64), self.assertRaises(ValueError):
            self.invoke("check")
        with patch("weekly_forward.scripts", return_value={}), self.assertRaisesRegex(ValueError, "研究コード"):
            self.invoke("check")
        self.scope[next(iter(self.scope))]["months"] = 9
        self.args.scope.write_text(json.dumps(self.scope), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "対象"):
            self.invoke("check")
        self.args.scope.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "全対象"):
            self.invoke("check")

    def test_command_line_lock_and_inspect(self):
        f = self.f
        class FixedTime(study.datetime):
            @classmethod
            def now(cls, tz=None):
                return f.start.astimezone(tz)

        args = self.args
        common = ["--trial", str(f.root), "--history", str(f.root), "--scope", str(args.scope),
                  "--out", str(args.out), "--plan-sha", args.plan_sha, "--calendar-sha", args.calendar_sha]
        with patch("earnings_forward.datetime", FixedTime):
            with redirect_stdout(io.StringIO()) as first:
                study.main(["lock", *common])
            with redirect_stdout(io.StringIO()) as check:
                study.main(["check", *common, "--lock-sha", json.loads(first.getvalue())["sha256"]])
        self.assertEqual(json.loads(check.getvalue())["companies"], 2)

    def test_first_publication_timing_and_eligibility(self):
        first, second = self.rows
        utc = self.f.at(90).replace(hour=0).astimezone(timezone.utc)
        groups, counts = self.selection([second, dict(first, published=utc.isoformat())])
        self.assertEqual(counts, {"comparable": 2})
        self.assertEqual(groups["positive"], [dict(code=first["code"], release=self.f.days[90])])
        self.assertEqual(len(groups["growth"]), 2)
        groups, counts = self.selection([dict(first, op=0, prior_op=-5), dict(second, sales=170)])
        self.assertEqual(groups["growth"], [])
        rows = [dict(first, published=self.f.end.isoformat()),
                dict(second, metric="incomparable", reason="different measure")]
        groups, counts = self.selection(rows)
        self.assertEqual(counts, dict(no_entry_day=1, incomparable=1))
        self.assertEqual(groups, dict(positive=[], growth=[]))

    def test_refuse_later_correction_future_missing_and_substitution(self):
        a, b = self.rows
        for replace in (dict(version="corrected"), dict(months=True), dict(months=6), dict(code=b["code"]),
                        dict(published=self.f.at(83).isoformat()), dict(published=self.f.days[91]),
                        dict(published=(self.f.end + timedelta(days=1)).isoformat()), dict(sha256=b["sha256"]),
                        dict(parent_million=True), dict(prior_sales=0), dict(source="http://example.org"),
                        dict(metric="incomparable", reason=""), dict(metric="adjusted")):
            with self.subTest(replace=replace), self.assertRaises(ValueError):
                self.selection([dict(a, **replace), b])
        with self.assertRaises(ValueError):
            self.selection([a])
        self.args.source[0].write_text("modified", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.selection([a, b])

    def test_check_no_score_no_releases_and_recovery(self):
        self.lock()
        f = self.f
        self.args.releases.unlink()
        f.capture(86, f.rows(84, 86))
        with patch("earnings_portfolio.simulate") as simulate:
            self.assertEqual(self.invoke("check", f.at(86))["matched"], 2)
            self.assertEqual(self.invoke("check", f.at(87))["missing"], [f.days[87]])
            for now in (f.at(86), f.end):
                with self.assertRaisesRegex(ValueError, "全営業日"):
                    self.invoke("score", now)
            simulate.assert_not_called()
        self.assertFalse((self.args.out / "results").exists())

    def test_only_score_after_original_and_never_overwrite(self):
        self.lock()
        f = self.f
        with patch("swing.forward.compare", return_value="fixture"):
            f.capture(144, f.rows(84, 144))
        score = next((f.root / "scores").glob("*.json"))
        data = score.read_bytes()
        score.unlink()
        with self.assertRaisesRegex(ValueError, "採点完了"):
            self.invoke("score", f.end)
        score.write_bytes(data)
        result = self.invoke("score", f.end)
        path = Path(result["result"])
        report = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(report["coverage"], {"comparable": 2})
        self.assertEqual(set(report["accounts"]), {"base", "growth", "positive"})
        self.assertEqual(report["accounts"]["positive"]["selection"]["selected"], 1)
        self.assertEqual(report["lock_sha"], self.args.lock_sha)
        self.args.releases.write_text(json.dumps(self.rows[::-1]), encoding="utf-8")
        self.assertEqual(result, self.invoke("score", f.end))
        self.rows[0]["sales"] += 1
        self.args.releases.write_text(json.dumps(self.rows), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "既存"):
            self.invoke("score", f.end)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), report)

    def test_comparison_without_comparable_information_is_not_a_result(self):
        self.lock()
        f = self.f
        with patch("swing.forward.compare", return_value="fixture"):
            f.capture(144, f.rows(84, 144))
        with self.assertRaisesRegex(ValueError, "全社"):
            self.args.releases.write_text(json.dumps(self.rows[:1]), encoding="utf-8")
            self.invoke("score", f.end)
        self.assertFalse((self.args.out / "results").exists())
        rows = [dict(v, metric="incomparable", reason="different measure") for v in self.rows]
        self.args.releases.write_text(json.dumps(rows), encoding="utf-8")
        self.assertEqual(self.invoke("score", f.end)["status"], "no_comparable")
