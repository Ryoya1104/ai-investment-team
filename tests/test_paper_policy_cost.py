from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import paper_policy_cost as cost
from tests.test_paper_policy_forward import prepare, populate, book, forward


class CostTest(TestCase):
    def setUp(self):
        self.samples = list(cost.replay.demo())
        self.report = cost.replay.compare(self.samples)

    def test_incremental_costs_once_and_no_unfilled_fee(self):
        result = cost.analyze(self.report, 5, 30, 100)
        lead = result["accounts"]["value"]["lead"]
        self.assertEqual(lead["turnover_yen"], 18800)
        self.assertEqual(lead["extra_yen"], 9.4)
        self.assertEqual(lead["net_yen"], -1318.8)
        self.assertEqual(lead["drawdown_pct"], round(100*(300290-298681.2)/300290, 3))
        self.assertEqual(result["primary"]["net_gap_yen"], 0)
        pair = result["secondary"]["value"]
        self.assertEqual(pair["single"]["net_gap_yen"], -1288.8)
        self.assertEqual(pair["single"]["status"], "no_fills")
        self.assertEqual(pair["rule"]["status"], "identical_fills")
        self.assertEqual(pair["rule"]["net_gap_yen"], -100)
        self.assertIsNone(pair["rule"]["break_even_extra_ai_yen"])

    def test_open_only_buy_and_zero_cost_reproduce(self):
        report = cost.replay.compare(self.samples[:2])
        a = cost.analyze(report, 5, 0, 0)["accounts"]["switch"]["lead"]
        self.assertEqual((a["turnover_yen"], a["net_yen"]), (10000, 290))
        for p, group in cost.analyze(self.report, 0, 0, 0)["accounts"].items():
            for arm, account in group.items():
                raw = self.report["accounts"][p][arm]
                self.assertEqual(account["net_yen"], raw["net"])
                self.assertEqual(account["drawdown_pct"], raw["drawdown"])

    def test_distinct_fills_and_coverage(self):
        # 3役だけが初日に見送り、翌日に別の指値を出す。
        self.samples[0][4]["S01"]["分析"]["評価"] = "候補"
        self.samples[0][4]["S01"]["統括"]["評価"] = "保留"
        self.samples[1][3]["S01"]["screen"].update(limit=98, stop=86, width=10)
        def pair():
            report = cost.replay.compare(self.samples)
            return cost.analyze(report, 0, 20, 80)["secondary"]["value"]["single"]
        row = pair()
        self.assertEqual(row["status"], "compared")
        self.assertAlmostEqual(row["net_gap_yen"], row["trading_gap_yen"]-60)
        self.assertEqual(row["break_even_extra_ai_yen"], row["trading_gap_yen"])
        self.samples[-1] = (*self.samples[-1][:-1], True)
        self.assertIsNone(pair()["break_even_extra_ai_yen"])

    def test_reject_invalid_inputs_and_cost_mismatch(self):
        for n in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                cost.analyze(self.report, 0, n, 1)
        self.report["accounts"]["switch"]["lead"]["fees"] += 1
        with self.assertRaises(ValueError):
            cost.analyze(self.report, 5, 0, 0)

    def test_verified_score_only(self):
        with TemporaryDirectory() as tmp:
            args, days, api, prior = prepare(Path(tmp))
            args.sha = forward.run(args, book.moment(days[0], 22))["sha"]
            end = book.moment(days[-2], 22)
            populate(args, days, api, prior)
            with self.assertRaises(ValueError):
                cost.verified(args, end)
            args.action = "score"
            forward.run(args, end)
            saved, _ = cost.verified(args, end)
            result = cost.analyze(saved, 1, 0, 20)
            self.assertEqual(result["primary"]["status"], "no_fills")
            self.assertEqual(result["accounts"]["value"]["lead"]["net_yen"], -20)
