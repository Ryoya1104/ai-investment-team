import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, call

from trial_reconnect import market_screen, resume_once


class ReconnectTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 5, 7, 12, tzinfo=timezone.utc)
        self.day = "2026-05-07"
        self.report = dict(latest="missing", days=[dict(attempt="failed")],
                           recovery=dict(state="available", missing=["2026-05-06", self.day]))
        self.read = Mock(return_value=self.report)
        self.request = Mock(return_value=True)
        self.screen = Mock(return_value="main")
        self.idle = Mock(return_value=True)
        self.clock = Mock(return_value=self.now)

    def resume(self, wait=60):
        return resume_once(self.read, self.idle, self.request, screen=self.screen, clock=self.clock,
                           wait_seconds=wait)

    def test_missing_only_one_request_after_interactive_authentication(self):
        self.assertEqual(self.resume(), "requested")
        self.assertEqual(self.screen.call_args_list, [call(60, launch=True), call(0, launch=False)])
        self.assertEqual(self.read.call_count, 2)
        self.assertEqual(self.idle.call_count, 2)
        self.request.assert_called_once_with(self.day)

    def test_not_needed_invalid_or_not_yet_available(self):
        for state in ("waiting", "running", "review", "ended", "not_needed"):
            self.report["recovery"]["state"] = state
            self.assertEqual(self.resume(), "skip")
        self.report["recovery"].update(state="available", missing=["2026-05-06"])
        self.assertEqual(self.resume(), "skip")
        self.screen.assert_not_called()
        self.request.assert_not_called()

    def test_no_credential_or_request_on_login_close_visitor_or_unknown(self):
        for state in ("absent", "login", "closed", "visitor", "unknown"):
            self.screen.return_value = state
            self.assertEqual(self.resume(), state)
        self.screen.side_effect = ["main", "login"]
        self.assertEqual(self.resume(), "disconnected")
        self.request.assert_not_called()

    def test_another_attempt_or_filled_gap_cancels_the_request(self):
        other = deepcopy(self.report)
        other["days"].append(dict(attempt="failed"))
        saved = dict(self.report, latest="no_candidates", recovery=dict(state="not_needed", missing=[]))
        for after in (other, saved, dict(status="invalid")):
            self.read.side_effect = [self.report, after]
            self.assertEqual(self.resume(), "changed")
        self.request.assert_not_called()

    def test_date_change_before_or_after_final_screen(self):
        tomorrow = self.now + timedelta(hours=3)
        for times in ([self.now, tomorrow], [self.now, self.now, tomorrow]):
            self.clock.side_effect = times
            self.assertEqual(self.resume(), "changed")
        self.request.assert_not_called()

    def test_pending_slot_may_expire_or_fail_while_signing_in(self):
        for key in ("16:30", "20:30"):
            for state in ("failed", "incomplete", "absent"):
                with self.subTest(slot=key, state=state):
                    start = deepcopy(self.report)
                    slots = {"16:30": ["absent"], "20:30": ["pending"], "other": []}
                    slots[key] = ["pending"]
                    start["days"][-1] = dict(date=self.day, saved=False, slots=slots)
                    after = deepcopy(start)
                    after["days"][-1]["slots"][key] = [state]
                    self.read.side_effect = [start, after]
                    self.request.reset_mock()
                    self.assertEqual(self.resume(), "requested")
                    self.request.assert_called_once_with(self.day)

    def test_other_attempt_and_running_or_modified_evidence_cancel(self):
        start = deepcopy(self.report)
        slots = {"16:30": ["failed"], "20:30": ["pending"], "other": []}
        start["days"][-1] = dict(date=self.day, saved=False, slots=slots)
        for key, new in (("16:30", ["absent"]), ("20:30", ["running"]), ("20:30", ["complete"]),
                         ("20:30", ["failed", "failed"]), ("other", ["failed"])):
            after = deepcopy(start)
            after["days"][-1]["slots"][key] = new
            self.read.side_effect = [start, after]
            self.assertEqual(self.resume(), "changed")
        after = deepcopy(start)
        after["recovery"]["missing"] = [self.day]
        self.read.side_effect = [start, after]
        self.assertEqual(self.resume(), "changed")
        self.request.assert_not_called()

    def test_busy_before_and_after_authentication(self):
        self.idle.side_effect = [False, True, False]
        self.assertEqual(self.resume(), "busy")
        self.screen.assert_not_called()
        self.assertEqual(self.resume(), "busy")
        self.request.assert_not_called()

    def test_no_automatic_retry_or_success_claim_on_start_failure(self):
        self.request.return_value = False
        self.assertEqual(self.resume(), "not_started")
        self.request.assert_called_once_with(self.day)

    def test_bound_wait_and_no_external_side_effect(self):
        for seconds in (True, -1, 2, 901, 4.5):
            with self.assertRaises(ValueError):
                self.resume(seconds)
        with self.assertRaises(ValueError):
            market_screen(-1, launch=True)
        self.screen.assert_not_called()
        self.request.assert_not_called()
