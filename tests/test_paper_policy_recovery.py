from unittest import TestCase

import paper_policy_cost as cost
import paper_policy_recovery as recovery
import paper_policy_replay as replay
from swing.forward import digest


class RecoveryTest(TestCase):
    def setUp(self):
        self.samples = list(replay.demo())
        self.report = replay.compare(self.samples)
        self.accounts = cost.analyze(self.report, 0, 30, 100)["accounts"]
        self.days = [s[0] for s in self.samples]

    def check(self, *days):
        return recovery.analyze(self.samples, self.report, self.accounts, days)["value"]["lead"]

    def test_no_incident_is_identity_and_pending_is_not_a_loss(self):
        before = digest(self.report)
        row = self.check()
        self.assertEqual(row["delta"], 0)
        self.assertEqual(row["changed_fills"], [])
        pending = self.check(self.days[-1])
        self.assertEqual(pending["skipped_orders"], [self.days[-1]])
        self.assertEqual(pending["delta"], 0)
        self.assertFalse(pending["pending"])
        self.assertEqual(pending["skipped_outcomes"][self.days[-1]], dict(status="pending", net=None))
        first = self.check(self.days[0])
        self.assertEqual(first["later_orders"], [self.days[1]])
        self.assertEqual(first["direct"], -1209.4)
        self.assertEqual(digest(self.report), before)

    def test_prior_order_survives_and_period_fee_stays(self):
        row = self.check(self.days[1])
        self.assertNotIn(self.days[1], row["changed_fills"])
        self.assertEqual(row["net_yen"], self.accounts["value"]["lead"]["net_yen"])
        none = self.check(*self.days)
        self.assertEqual(none["net_yen"], -100)
        self.assertLess(none["delta"], 0)
        self.assertEqual(none["later_orders"], [])
        self.assertEqual(none["direct"], none["delta"])

    def test_invalid_day_and_inconsistent_baseline_rejected(self):
        with self.assertRaises(ValueError):
            self.check("2000-01-01")
        self.accounts["value"]["lead"]["net_yen"] += 1
        with self.assertRaises(ValueError):
            self.check(self.days[0])
