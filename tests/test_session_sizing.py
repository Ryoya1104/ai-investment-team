import unittest
from decimal import Decimal as D

from session_sizing import fee, plan, replay, stable
from tests.test_session_accounts import fixture


def option(limit=100, stop=90):
    return dict(limit=D(limit),stop=D(stop),ceiling=3000,code="33330",signal="2026-01-05",
                name="試験",width=10)


def example(prices):
    data,market,_ = fixture(prices)
    return {d:([option()] if i==0 else []) for i,d in enumerate(data["calendar"])},market


class SizingTests(unittest.TestCase):
    def test_budget_and_fees_at_boundary(self):
        self.assertIsNone(plan([option()],D(100000),100,1000,"normal"))
        r = plan([option()],D(100000),100,1000,"zero")
        self.assertEqual(r["planned"],1000)
        self.assertIsNone(plan([option(1000,999)],D(120000),100,1000,"normal"))
        self.assertIsNone(plan([option()],D(9999),100,2000,"zero"))
        self.assertIsNone(plan([option()],D(49000),100,"2%","zero"))

    def test_maximum_affordable_and_next_candidate(self):
        self.assertEqual(plan([option()],D(100000),"odd",1000,"normal")["n"],99)
        self.assertEqual(plan([option()],D(100000),"lots",2000,"normal")["n"],100)
        r = plan([option(),option(100,96)],D(100000),200,1000,"normal")
        self.assertEqual((r["stop"],r["n"]),(96,200))

    def test_price_and_spread_rounding(self):
        self.assertEqual(fee(D(500),100,"tier",True),55)
        self.assertEqual(fee(D(501),100,"tier",True),99)
        self.assertEqual(fee(D("100.5"),10,"spread",True),5)
        self.assertEqual(fee(D(500),33,"spread",False),66)

    def test_gap_can_exceed_loss_limit_and_halt(self):
        pool,quotes = example([(100,102,98,100),(100,103,96,99),(40,46,39,43)])
        day = list(pool)[-1]
        pool[day] = [dict(option(),signal=day)]
        result = replay((pool,quotes),100,1000,mode="zero",halt=True)
        self.assertEqual((result["trades"],result["net"],result["over"]),(1,-6000,1))
        self.assertEqual(result["halted"],day)
        self.assertEqual(result["submitted"],1)
        self.assertEqual(replay((pool,quotes),100,1000,"zero")["submitted"],2)

    def test_last_day_mark_and_strict_touch(self):
        inputs = example([(100,103,96,99),(103,105,100,104)])
        r = replay(inputs,100,2000,detail=True)
        self.assertEqual((r["net"],r["marked"],r["trades"]),(395,395,0))
        self.assertEqual(replay(inputs,100,2000,strict=True)["net"],0)
        self.assertEqual(r["orders"][0]["n"],100)

    def test_separate_years_and_cost_required(self):
        row = dict(net=1000,trades=15)
        data = dict(dd=5,no_two=20,early=row,late=row,high=row,double=row,strict=row,cost=row)
        self.assertTrue(stable(data))
        self.assertFalse(stable(dict(data,early=dict(row,trades=14))))
        self.assertFalse(stable(dict(data,cost=dict(row,net=-1))))
