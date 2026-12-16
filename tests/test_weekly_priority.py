import unittest
from copy import deepcopy
from dataclasses import replace

from swing.backtest import BENCHMARK_CODE
from swing.paper import Pick
from swing.synthetic import make_market
from tests.test_candidate_order import fixture
from weekly_priority import experiment, overlap, simulate
from weekly_review import review, week


class PriorityTest(unittest.TestCase):
    def test_unfilled_replaces_order_and_changes_later_capacity(self):
        data, days, records = fixture()
        before = deepcopy(records)
        result = simulate(data, days, records, "low_first")
        self.assertEqual(records, before)
        changed, blocked = result["events"]
        self.assertEqual(changed["outcome"], "not_filled")
        self.assertEqual(changed["target_yen"], 0)
        self.assertAlmostEqual(changed["other_same_day_yen"], 50)
        self.assertAlmostEqual(changed["later_yen"], -125)
        self.assertAlmostEqual(changed["delta_yen"], -75)
        self.assertEqual(blocked["outcome"], "skipped")
        self.assertIsNone(blocked["reference_5"])
        self.assertEqual(blocked["delta_yen"], 0)

    def test_middle_candidate_can_win_while_the_account_loses(self):
        data, days, records = fixture()
        records[0].picks[1] = Pick("22220", "buy", 1050, 950, 100, 100)
        records[0].picks.append(Pick("33330", "buy", 2500, 2450, 100, 100))
        # 翌日から5日目だけ高く、期末までには元の価格に戻る。
        series = data["22220"]
        series[-2] = replace(series[-2], c=1058, ac=1058)
        result = simulate(data, days, records, "high_first")
        event = result["events"][0]
        self.assertEqual((event["code"], event["outcome"]), ("22220", "filled"))
        self.assertGreater(event["reference_5"]["excess"], 0)
        self.assertAlmostEqual(event["delta_yen"], -2.5)
        group = result["weeks"][week(days[0])]
        self.assertEqual(group["beat_etf"], 1)
        self.assertEqual(group["beat_etf_filled"], 1)
        self.assertEqual(group["beat_etf_filled_improved"], 0)

    def test_equal_totals_do_not_prove_the_same_improvements(self):
        a = dict(signal="2026-01-05", code="11110", outcome="filled",
                 reference_5=dict(excess=.02), delta_yen=120)
        b = dict(a, code="22220")
        c = dict(a, signal="2026-01-06")
        result = overlap([a, dict(b, delta_yen=-1), c], [dict(a, delta_yen=-1), b])
        self.assertEqual((result["low_only"], result["common"]), (1, 2))
        self.assertEqual(result["improved_both"], [])
        self.assertEqual(overlap([a], [a])["improved_both"], [dict(signal=a["signal"], code=a["code"])])

    def test_pending_is_not_a_zero_return(self):
        data, days, records = fixture()
        records[-1].picks = records[0].picks
        last = simulate(data, days, records, "low_first")["events"][-1]
        self.assertEqual(last["outcome"], "pending")
        self.assertIsNone(last["delta_yen"])
        self.assertIsNone(last["reference_5"])

    def test_reconcile_with_weekly_and_cut_off_future(self):
        market = make_market(n_days=250)
        bars = market[BENCHMARK_CODE]
        start, end = bars[90].date, bars[-3].date
        result = experiment(market, start, end)
        base = review(market, start, end)
        for order, path in result["paths"].items():
            self.assertAlmostEqual(path["net"], base["paths"][order]["market"]["pnl"])
            self.assertGreater(len(path["events"]), 0)
            for item in path["events"]:
                if item["delta_yen"] is not None:
                    self.assertAlmostEqual(item["delta_yen"], item["target_yen"] +
                                           item["other_same_day_yen"] + item["later_yen"])
        bars[-1] = replace(bars[-1], c=float("nan"))
        self.assertEqual(result, experiment(market, start, end))
