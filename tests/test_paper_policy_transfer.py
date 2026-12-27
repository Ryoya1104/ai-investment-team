from unittest import TestCase

from paper_policy_transfer import choose, evaluate, walk


def result(gap, high, status="compared", incomplete=False):
    def rate(delta):
        def account(net):
            return dict(net_yen=net, drawdown_pct=1, ai_yen=10)
        accounts = dict(value=dict(lead=account(-100)), switch=dict(lead=account(-100+delta)))
        return dict(filtered=dict(accounts=accounts, primary=dict(net_gap_yen=delta, status=status)))
    return dict(report=dict(rates={"5": rate(gap), "10": rate(high)}, incomplete_coverage=incomplete))


class TransferTest(TestCase):
    def test_require_two_comparable_positive_rates(self):
        self.assertEqual(choose(result(4, 1))["policy"], "switch")
        for data in (result(0, 2), result(3, -1), result(3, 5, "no_fills"), result(3, 5, "identical_fills")):
            self.assertEqual(choose(data)["policy"], "value")
        lone = result(1, 1)
        del lone["report"]["rates"]["10"]
        with self.assertRaises(ValueError):
            choose(lone)

    def test_only_preceding_period_can_change_selection(self):
        first, second = result(8, 5), result(2, -3)
        data = walk([first, second, result(5, 7)])
        self.assertEqual([r["policy"] for r in data["tests"]], ["switch", "value"])
        self.assertEqual(data["net_yen"], -203)
        self.assertEqual(data["versus_value"], -3)
        self.assertEqual(data["versus_switch"], -7)
        changed = walk([first, second, result(-12, -8)])
        self.assertEqual(data["tests"][0], changed["tests"][0])
        self.assertEqual(changed["tests"][1]["policy"], "value")
        self.assertEqual(walk([first, result(-10, 15)])["tests"][0]["policy"], "switch")

    def test_same_method_or_missing_coverage_cannot_prove_benefit(self):
        data = walk([result(1, 2), result(9, 5)])
        self.assertFalse(data["comparable_switch"])
        self.assertTrue(data["comparable_value"])
        self.assertFalse(walk([result(1, 2), result(0, 0, "identical_fills")])["comparable_value"])
        with self.assertRaises(ValueError):
            choose(result(3, 4, incomplete=True))
        with self.assertRaises(ValueError):
            evaluate(choose(result(1, 2)), result(0, 0, incomplete=True))
