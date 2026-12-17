from datetime import timedelta
from unittest.mock import Mock, patch

import team_preopen_run as trial
from tests.test_team_preopen_status import Fixture


class RunTest(Fixture):
    def start(self, n, *, register=True, execute=None):
        return trial.run(self.root, self.ledger, self.path, self.folder, n, self.clock,
                         register=register, client=lambda: self.client,
                         connect=lambda: (self.settings, execute or self.answer))

    def test_split_and_no_repeat(self):
        item, n = self.start(3)
        self.assertEqual(n, 3)
        self.assertEqual(item["deadline"], "2024-08-01T09:00:00+09:00")
        state, n = self.start(15)
        self.assertEqual(n, 15)
        self.assertIn("register", state["registrations"])
        self.assertNotIn("controls", state["registrations"])
        self.client._get.reset_mock()
        state, n = self.start(80)
        self.assertEqual(n, self.count-18)
        self.assertLess(self.count, 80)
        self.assertEqual(state["state"], "complete")
        self.assertEqual(list(state["registrations"]), ["register", "controls", "separate"])
        self.client._get.assert_not_called()
        before = self.files()
        self.now += timedelta(days=2)
        with patch.object(trial, "session", side_effect=AssertionError):
            self.assertEqual(self.start(0), (state, 0))
            self.assertEqual(self.start(80, execute=Mock(side_effect=AssertionError)), (state, 0))
        self.assertEqual(before, self.files())

    def test_calendar_and_initial_saved_before_extra(self):
        def submit(model, job):
            if "_trial" in job["name"]:
                self.assertTrue((self.ledger/(self.day+".json")).exists())
            return self.answer(model, job)
        item, n = self.start(14, execute=submit)
        self.assertEqual(n, 14)
        self.client._get.assert_called_once()
        self.assertEqual(item["step"], "repeat")
        self.assertIn("register", item["registrations"])
        status, n = self.start(4, execute=submit)
        self.assertEqual((n, status["step"]), (4, "repeat"))
        self.client._get.assert_called_once()

    def test_zero_bad_limit_or_clock(self):
        before = self.files()
        for n, register in [(-1, True), (True, True), (81, True), (1, False)]:
            with self.assertRaises(ValueError):
                self.start(n, register=register)
        with patch.object(trial.forward, "root_dir", return_value=self.root), \
                patch.object(trial.forward, "ledger_path", return_value=self.ledger), \
                patch.object(trial, "session", side_effect=AssertionError):
            args = ["--input", str(self.path), "--folder", str(self.folder)]
            self.assertEqual(trial.main(args+["--limit", "0"]), 0)
            with self.assertRaises(SystemExit):
                trial.main(args+["--limit", "1"])
        self.assertEqual(self.start(0)[1], 0)
        self.client._get.assert_not_called()
        self.now = self.now.replace(hour=9, minute=0)
        status, n = self.start(80)
        self.assertEqual((status["state"], n), ("closed", 0))
        self.assertEqual(self.files(), before)

    def test_deadline_stops_before_another_request(self):
        def advance(model, job):
            self.now = self.now.replace(hour=9, minute=0)
            return self.answer(model, job)
        status, n = self.start(80, execute=advance)
        self.assertEqual((status["state"], n), ("closed", 1))
        self.assertEqual(len(list(self.folder.rglob("started"))), 1)
        self.assertFalse(self.ledger.exists())

    def test_model_error_and_settings_mismatch(self):
        self.start(1)
        self.settings = dict(cli="other")
        with self.assertRaises(ValueError):
            self.start(2)
        self.settings = dict(cli="test")
        status, n = self.start(10, execute=Mock(side_effect=RuntimeError))
        self.assertEqual((status["state"], n), ("held", 1))
        self.client._get.reset_mock()
        # 初回の未登録時。通信しない追認では、一回分のカレンダーから期限を補わない。
        self.assertEqual(self.start(80), (dict(status, deadline=None), 0))
        self.client._get.assert_not_called()
        self.assertEqual(self.count, 1)
