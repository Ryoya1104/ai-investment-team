from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import paper_book as book
import paper_policy_forward as forward
import paper_policy_protocol as protocol
from tests.test_paper_policy_forward import prepare, populate


class ProtocolTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.args, self.days, self.api, self.prior = prepare(Path(tmp.name))
        self.now = book.moment(self.days[0], 22)
        self.end = book.moment(self.days[-2], 22)
        self.args.sha = forward.run(self.args, self.now)["sha"]
        self.args.fee_bps = 10
        self.args.single_yen = 30.0
        self.args.lead_yen = 100.0

    def lock(self):
        receipt = protocol.run(self.args, self.now)
        self.args.receipt = receipt["receipt"]
        self.args.action = "check"
        for k in ("fee_bps", "single_yen", "lead_yen"):
            delattr(self.args, k)

    def test_no_early_replay_or_second_plan(self):
        with patch("paper_policy_scenarios.run", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                protocol.run(self.args, book.moment(self.days[1], 9))
            self.lock()
            state = protocol.run(self.args, self.now)
            self.assertEqual(state["status"], "waiting")
            self.assertNotIn("primary", state)
            with patch.object(self.args, "action", "lock"), self.assertRaises(ValueError):
                protocol.run(self.args, self.now)
            self.args.action = "score"
            with self.assertRaises(ValueError):
                protocol.run(self.args, self.now)
        self.assertFalse((self.args.out/"scenario-score").exists())

    def test_both_receipts_code_and_exact_bytes_required(self):
        self.lock()
        for field in ("receipt", "sha"):
            with patch.object(self.args, field, "0"*64), self.assertRaises(ValueError):
                protocol.run(self.args, self.now)
        with patch.object(protocol, "sources", return_value={}), self.assertRaises(ValueError):
            protocol.run(self.args, self.now)
        path, = (self.args.out/"scenario-plan").glob("*.json")
        path.write_bytes(path.read_bytes()+b" ")
        with self.assertRaises(ValueError):
            protocol.run(self.args, self.now)

    def test_no_short_calendar_or_redirect(self):
        with patch.object(protocol, "business_days", return_value=self.days), self.assertRaises(ValueError):
            protocol.run(self.args, self.now)
        target = self.args.out/"scenario-plan"
        try:
            target.symlink_to(self.args.home, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        with self.assertRaises(ValueError):
            protocol.run(self.args, self.now)

    def test_wait_for_parent_score_and_reproduce_without_overwriting(self):
        self.lock()
        populate(self.args, self.days, self.api, self.prior)
        self.assertEqual(protocol.run(self.args, self.end)["status"], "awaiting_score")
        self.args.action = "score"
        with self.assertRaises(ValueError):
            protocol.run(self.args, self.end)
        forward.run(self.args, self.end)
        files = {p:p.read_bytes() for p in self.args.out.rglob("*.json")}
        result = protocol.run(self.args, self.end)
        self.assertEqual(result["primary"]["status"], "no_fills")
        self.assertFalse(result["primary"]["comparable"])
        self.assertEqual(result, protocol.run(self.args, self.end))
        self.assertEqual(files, {p:p.read_bytes() for p in files})
        path, = (self.args.out/"scenario-score").glob("*.json")
        with patch.object(self.args, "action", "verify"):
            verified = protocol.run(self.args, self.end)
            self.assertEqual(protocol.digest(verified), result["result_sha"])
        path.write_text("{}")
        with patch.object(self.args, "action", "verify"), self.assertRaises(ValueError):
            protocol.run(self.args, self.end)
        with self.assertRaises(ValueError):
            protocol.run(self.args, self.end)
        self.assertEqual(path.read_text(), "{}")
