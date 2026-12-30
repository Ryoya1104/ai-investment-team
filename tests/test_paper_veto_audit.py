from unittest import TestCase

import paper_veto_audit as audit


class AuditTest(TestCase):
    def test_reconcile_order_status_for_both_policies_and_reject_changed_scores(self):
        samples = list(audit.replay.demo())
        for sample in samples:
            sample[4]["S01"].update({"統括": {"評価": "保留"}, "反証": {"評価": "重大", "根拠": "T4"}})
        costs = dict(single_yen=30, lead_yen=100)
        base = audit.replay.book.RULES["fee_bps"]
        account = audit.cost.analyze(audit.replay.compare(samples), 0, **costs)
        expected = dict(excluded={}, rates={str(base): dict(filtered=account)})

        def events(policy):
            return list(audit.at_rate(samples, samples, policy, expected, costs, base).values())

        self.assertEqual([e["reason"] for e in events("value")], ["closed", "holding", "unfilled", "pending"])
        rows = events("switch")
        self.assertEqual([e["reason"] for e in rows], ["closed", "policy", "policy", "pending"])
        self.assertAlmostEqual(rows[0]["rule_net"], -1209.4)
        self.assertIsNone(rows[-1]["rule_net"])
        account["accounts"]["switch"]["rule"]["net_yen"] += 1
        with self.assertRaises(ValueError):
            events("switch")

    def test_exclusions_precede_slot_and_order_checks(self):
        def classify(selected, removed, rule=None, lead=None):
            return audit.classify("S01", "A", "day", selected, removed,
                                  rule or {}, lead or {}, dict(held=None, next="other"))

        order = {("day", "A"): dict(status="open")}
        self.assertEqual(classify([], ["S01"]), "earnings")
        self.assertEqual(classify(["S01"], []), "other_order")
        self.assertEqual(classify(["S01"], [], order), "open")
        with self.assertRaises(ValueError):
            classify([], ["S01"], order)
        with self.assertRaises(ValueError):
            classify(["S01"], ["S01"])
        with self.assertRaises(ValueError):
            classify(["S01"], [], lead=order)
