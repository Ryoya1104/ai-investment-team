import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from tests import test_weekly_forward as fixture
import weekly_ai_forward as audit


class ForwardCostTest(unittest.TestCase):
    def setUp(self):
        case = self.case = fixture.WeeklyForwardTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.lock()
        self.args = case.args
        self.args.ai_yen = 120
        self.end = case.f.end

    def capture(self):
        with patch("swing.forward.compare", return_value="fixture"):
            self.case.f.capture(144, self.case.f.rows(84, 144))

    def score(self):
        self.capture()
        return Path(self.case.invoke("score", self.end)["result"])

    def test_block_early_missing_and_unscored(self):
        with patch("weekly_forward.evaluate") as evaluate, patch("weekly_ai_paths.study") as study:
            with self.assertRaisesRegex(ValueError, "営業日"):
                audit.run(self.args, self.case.f.start)
            with self.assertRaisesRegex(ValueError, "営業日"):
                audit.run(self.args, self.end)
            self.capture()
            with self.assertRaisesRegex(ValueError, "週次研究"):
                audit.run(self.args, self.end)
            evaluate.assert_not_called()
            study.assert_not_called()

    def test_verify_both_scores_before_reporting(self):
        path = self.score()
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["weekly"]["samples_digest"] = "changed"
        path.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "再計算"):
            audit.run(self.args, self.end)
        next((self.args.trial / "scores").glob("*.json")).unlink()
        with patch("weekly_forward.evaluate") as evaluate:
            with self.assertRaisesRegex(ValueError, "本試験"):
                audit.run(self.args, self.end)
            evaluate.assert_not_called()

    def test_read_only_replay_and_changed_input(self):
        self.score()

        def snapshot():
            return {p: (fixture.sha(p), p.stat().st_mtime_ns)
                    for root in (self.args.trial, self.args.out.parent)
                    for p in root.rglob("*") if p.is_file()}

        before = snapshot()
        with patch("trial_feed.fetch") as fetch, patch("model_calls.collect") as calls, \
                patch("swing.forward.compare") as score:
            report = audit.run(self.args, self.end)
            self.assertEqual(report["source_stage"], "completed_research")
            self.assertEqual(report["lock_sha"], self.args.lock_sha)
            self.assertEqual(report["paths"], 3)
            self.assertEqual(self.args.action, "score")
            fetch.assert_not_called()
            calls.assert_not_called()
            score.assert_not_called()
        self.assertEqual(before, snapshot())
        with patch.object(self.args, "lock_sha", "0" * 64), self.assertRaises(ValueError):
            audit.run(self.args, self.end)
        self.args.source.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            audit.run(self.args, self.end)

    def test_cli_rejects_nonfinite_cost(self):
        opts = []
        for key in ("trial", "history", "ideas", "sectors", "source", "out",
                    "plan_sha", "calendar_sha", "lock_sha"):
            opts.extend(["--" + key.replace("_", "-"), str(getattr(self.args, key))])
        with redirect_stdout(StringIO()) as output, redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            audit.main(opts + ["--ai-yen", "nan"])
        self.assertEqual(error.exception.code, 2)
        self.assertEqual(output.getvalue(), "")
