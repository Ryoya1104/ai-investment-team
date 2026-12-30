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
        expected = dict(excluded={}, rates={str(base): dict(filtered=account, original=account)})

        def events(policy):
            return list(audit.at_rate(samples, samples, policy, expected, costs, base).values())

        self.assertEqual([e["reason"] for e in events("value")], ["closed", "holding", "unfilled", "pending"])
        rows = events("switch")
        self.assertEqual([e["reason"] for e in rows], ["closed", "policy", "policy", "pending"])
        self.assertAlmostEqual(rows[0]["rule_net"], -1209.4)
        self.assertIsNone(rows[-1]["rule_net"])
        # 初日の仮注文を決算予定で外すと、翌日の保有枠が空いて別の注文が生じる。
        d, tomorrow, market, firms, answers, expired = samples[0]
        retained = [(d, tomorrow, market, {}, answers, expired), *samples[1:]]
        filtered = audit.cost.analyze(audit.replay.compare(retained), 0, **costs)
        expected["excluded"] = {d: ["S01"]}
        expected["rates"][str(base)]["filtered"] = filtered
        result = audit.at_rate(samples, retained, "value", expected, costs, base)
        self.assertEqual(result[d, "S01"]["reason"], "earnings")
        self.assertEqual(result[d, "S01"]["before"]["reason"], "closed")
        self.assertEqual(result[tomorrow, "S01"]["before"]["reason"], "holding")
        self.assertEqual(result[tomorrow, "S01"]["reason"], "gap_cancelled")
        account["accounts"]["switch"]["rule"]["net_yen"] += 1
        with self.assertRaises(ValueError):
            audit.at_rate(samples, retained, "switch", expected, costs, base)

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

    def test_change_matches_both_arms_without_deducting_period_fee_twice(self):
        def sample(lead, rule, status):
            pair = dict(status=status, trading_gap_yen=lead+100-rule, net_gap_yen=lead-rule, ai_gap_yen=100)
            return dict(accounts={"value": dict(lead=dict(net_yen=lead), rule=dict(net_yen=rule))},
                        secondary={"value": dict(rule=pair)})

        effects = dict(lead=dict(delta=10), rule=dict(delta=60))
        rate = dict(original=sample(-100, -60, "no_fills"), filtered=sample(-90, 0, "compared"),
                    effect={"value": effects})
        data = audit.earnings_comparison(rate, "value")
        self.assertFalse(data["comparable"])
        self.assertEqual((data["original"]["net"], data["filtered"]["net"], data["change"]), (-40, -90, -50))
        effects["rule"]["delta"] = 50
        with self.assertRaises(ValueError):
            audit.earnings_comparison(rate, "value")
