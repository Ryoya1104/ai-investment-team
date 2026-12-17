import unittest
from unittest.mock import patch

from session_market import STATES, grouped, only, qualifies, regime, stats


class MarketTests(unittest.TestCase):
    def test_bounds(self):
        self.assertEqual([regime(v) for v in (1, 0.99, -0.99, -1)], ["上昇","横ばい","横ばい","下落"])
        with self.assertRaises(ValueError):
            regime(float("nan"))

    def test_combination_is_conjunction_with_inclusive_bounds(self):
        for value in (100_000_000, 99_999_999):
            for stop in (970, 969):
                flags = dict(value=value == 100_000_000, risk=stop == 970)
                result = qualifies(dict(value=value),dict(limit=1000, stop=stop),flags)
                self.assertEqual(result, all(flags.values()))
        with self.assertRaises(ValueError):
            qualifies(dict(value=1),dict(limit=1000,stop=970),dict(value=True,risk=True))

    def test_assign_by_signal_and_reconcile(self):
        market = {d:dict(primary=v) for d,v in zip("abc",STATES)}
        orders = [dict(signal="a",due="b",fill="b",sold="c",pnl=25),
                  dict(signal="c",due=None)]
        result = dict(orders=orders, wins=1,trades=1,realized=25,unfilled=0,active=False,submitted=2)
        g = grouped(result,list(market),market,"primary")
        self.assertEqual(g["上昇"]["rate"],100)
        self.assertIsNone(g["横ばい"]["rate"])
        self.assertEqual(g["下落"]["pending"],1)
        self.assertIsNone(g["下落"]["rate"])
        with self.assertRaises(ValueError):
            grouped(dict(result,realized=30),list(market),market,"primary")

    def test_nonexecutions_and_open_positions(self):
        rows = [dict(due="b"),dict(due="d",fill="d"),dict(due="f",fill="f",sold="g",pnl=0)]
        r = stats(rows)
        self.assertEqual((r["closed"],r["unfilled"],r["held"],r["rate"]),(1,1,1,0))

    def test_restriction_keeps_dates_and_exit_prices(self):
        days = list("abc")
        market = {d:dict(primary=s) for d,s in zip(days,STATES)}
        periods = {d:[d] for d in days}
        quotes = {d:{"price":100} for d in days}
        with patch("session_market.entry.rerun") as replay, patch("session_market.entry.metrics"):
            only((days,periods,{},quotes,{}),market,"上昇")
            subset, key = replay.call_args.args
        self.assertEqual(key,"both")
        self.assertEqual(subset[0],days)
        self.assertEqual(subset[1],dict(a=["a"],b=[],c=[]))
        self.assertEqual(subset[3],quotes)
        self.assertEqual(periods["b"],["b"])
