import copy
import unittest
from dataclasses import replace

from candidate_order import all_orders, decisions, experiment, shuffled, simulate
from swing.account import Account, Trade
from swing.backtest import BENCHMARK_CODE
from swing.bars import Bar
from swing.paper import DayRecord, IfdResult, Pick
from swing.synthetic import business_dates, make_market
from weekly_trials import experiment as weekly


def fixture():
    days = business_dates("2025-12-01", 28)
    market = {}
    for code, price in (("11110", 1000), ("22220", 1050), ("33330", 2500), (BENCHMARK_CODE, 2000)):
        market[code] = [Bar(d, code, price, price + 10, price - 10, price, 100000, price * 100000,
                            price, price + 10, price - 10, price, 100000) for d in days]
    recs = [DayRecord(d) for d in days[21:]]
    recs[0].picks = [Pick(c, "buy", 1000, 950, 100, 100) for c in ("11110", "22220")]
    recs[2].picks = [Pick("33330", "buy", 2500, 2450, 100, 100)]
    return market, days[21:], recs


class OrderTest(unittest.TestCase):
    def test_one_change_also_affects_later_buying_power(self):
        market, days, records = fixture()
        before = copy.deepcopy(records)
        result = simulate(market, days, records, 3)
        self.assertEqual(records, before)
        reverse = result["accounts"]["reverse"]
        self.assertEqual(reverse["days_changed"], 1)
        self.assertEqual(reverse["order_days"], 2)
        self.assertEqual(reverse["fill_days"], 2)
        self.assertEqual(reverse["comparison"]["status"], "compared")
        self.assertAlmostEqual(reverse["comparison"]["delta"], -75)
        event, = result["isolated_reverse"]
        self.assertEqual(event["date"], days[0])
        self.assertEqual(event["accepted_paths"], 3)
        self.assertEqual(event["comparison"], reverse["comparison"])
        self.assertEqual(result["accounts"]["momentum"]["comparison"]["status"], "no_change")
        self.assertEqual(result["exhaustive"], dict(status="complete", orders=2, cases=6,
                                                   losses=6, profit_range=[-125, -50]))

    def test_product_of_daily_permutations_and_limit(self):
        _, _, recs = fixture()
        recs[2].picks += recs[0].picks
        variants = all_orders(recs, [0, 2])
        keys = {tuple(tuple(p.code for p in r.picks) for r in v) for v in variants}
        self.assertEqual(len(keys), 12)
        recs[3].picks = recs[2].picks
        self.assertEqual(all_orders(recs, [0, 2, 3]), [])
        self.assertEqual(all_orders(recs, []), [recs])

    def test_full_capacity_and_no_orders(self):
        market, days, records = fixture()
        records[0].picks[0].shares = 300
        records[2].picks = copy.deepcopy(records[0].picks)
        result = simulate(market, days, records, 2)
        event = result["isolated_reverse"][1]
        self.assertEqual(event["accepted_paths"], 0)
        self.assertEqual(event["comparison"]["status"], "no_change")
        records[0].picks = []
        records[2].picks = []
        result = simulate(market, days, records, 2)
        self.assertFalse(result["isolated_reverse"])
        self.assertIsNone(result["accounts"]["base"]["profit"])
        self.assertEqual(result["accounts"]["reverse"]["comparison"]["status"], "no_fills")
        self.assertEqual(result["exhaustive"]["status"], "no_fills")
        self.assertNotIn("profit_range", result["exhaustive"])

    def test_draw_is_reproducible_and_preserves_picks(self):
        _, _, records = fixture()
        rec = records[0]
        before = copy.deepcopy(rec)
        seen = set()
        for i in range(12):
            draw = shuffled(rec, i)
            self.assertCountEqual(draw.picks, rec.picks)
            self.assertEqual(draw, shuffled(replace(rec, picks=rec.picks[::-1]), i))
            seen.add(draw.picks[0].code)
        self.assertEqual(len(seen), 2)
        self.assertEqual(rec, before)

    def test_pending_and_unfilled_count_as_orders_only(self):
        account = Account(300000, trades=[
            Trade("A", "day1", 100, IfdResult("A", False, reason="not_filled")),
            Trade("B", "day2", 200, IfdResult("B", False, reason="pending"))])
        orders, fills = decisions(account)
        self.assertEqual(orders, {"day1": [("A", 100)], "day2": [("B", 200)]})
        self.assertFalse(fills)

    def test_base_matches_weekly_and_future_is_ignored(self):
        market = make_market(15, 200)
        bench = market[BENCHMARK_CODE]
        start, end = bench[85].date, bench[-2].date
        result = experiment(market, start, end, 5)
        self.assertEqual(result["accounts"]["base"], weekly(market, start, end, 5)["accounts"]["base"])
        bench[-1] = replace(bench[-1], c=float("nan"))
        self.assertEqual(result, experiment(dict(reversed(list(market.items()))), start, end, 5))

    def test_reject_invalid_controls(self):
        market, days, records = fixture()
        for paths in (0, -1, 2.5, True):
            with self.assertRaises(ValueError):
                simulate(market, days, records, paths)
        with self.assertRaises(ValueError):
            simulate(market, days, records[:-1], 1)
        records[0].picks.reverse()
        with self.assertRaises(ValueError):
            simulate(market, days, records, 1)
        records[0].picks = [records[0].picks[0]] * 2
        with self.assertRaises(ValueError):
            simulate(market, days, records, 1)
