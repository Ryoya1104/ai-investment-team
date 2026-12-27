from datetime import timedelta
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import paper_policy_holdout as holdout
from paper_book import moment
from tests.test_paper_policy_transfer import result


class HoldoutTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.deadline = moment("2026-03-09", 9)
        self.at = moment("2026-03-06", 21)
        self.args = SimpleNamespace(action="lock", seal=None, study=[])
        for i, (day, end) in enumerate((("2026-02-05", "2026-03-06"), ("2026-03-06", "2026-03-09"))):
            folder = base/str(i)
            path = folder/"scenario-plan"/(day+".json")
            path.parent.mkdir(parents=True)
            data = dict(date=day, days=[end], costs={"fee_bps": 10}, sealed_at=self.at.isoformat())
            holdout.save_once(path.parent, day, data, indent=2)
            self.args.study.append((folder, "parent", hashlib.sha256(path.read_bytes()).hexdigest()))
        self.folder = folder/"holdout-plan"
        self.state = dict(first=end, last=end, status="waiting", recorded=0)
        for target, value in (("protocol.run", self.state), ("verify_period", result(2, 1))):
            mock = patch("paper_policy_holdout."+target, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def test_late_registration_and_clock_rollback_leave_no_plan(self):
        for final in (self.deadline, self.at - timedelta(seconds=1)):
            with self.assertRaises(ValueError):
                holdout.run(self.args, iter([self.at, final]).__next__)
            self.assertFalse(self.folder.exists())
        self.state["recorded"] = 1
        with self.assertRaises(ValueError):
            holdout.run(self.args, lambda: self.at)
        self.assertFalse(self.folder.exists())

    def test_reject_repeat_early_results_and_changed_record(self):
        def run():
            return holdout.run(self.args, lambda: self.at)

        locked = run()
        with self.assertRaises(ValueError):
            run()
        self.args.seal = locked["seal"]
        self.args.action = "check"
        self.assertEqual(run(), dict(self.state, policy="switch"))
        self.args.action = "verify"
        with self.assertRaises(ValueError):
            run()
        self.args.action = "check"
        path, = self.folder.glob("*.json")
        path.write_text("{}")
        with self.assertRaises(ValueError):
            run()
        self.assertEqual(path.read_text(), "{}")

    def test_link_or_wrong_period_must_not_create_a_plan(self):
        self.args.study.reverse()
        with self.assertRaises(ValueError):
            holdout.run(self.args, lambda: self.at)
        self.args.study.reverse()
        outside = self.folder.parent/"other"
        outside.mkdir()
        try:
            self.folder.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("リンク作成権限なし")
        with self.assertRaises(ValueError):
            holdout.run(self.args, lambda: self.at)
        self.assertFalse(list(outside.iterdir()))

    def test_reject_changed_previous_result(self):
        locked = holdout.run(self.args, lambda: self.at)
        self.args.action, self.args.seal = "check", locked["seal"]
        with patch.object(holdout, "verify_period", return_value=result(2, -1)), self.assertRaises(ValueError):
            holdout.run(self.args, lambda: self.at)
