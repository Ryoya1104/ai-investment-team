from datetime import date
import unittest
from unittest.mock import patch

from swing.bars import readjust
from team_review import Budget, screen
import team_budget_review as money
import team_daily_review as daily
from tests.test_team_prices import bar


CODE = "10000"
DAY = "2026-08-20"
NOW = date.fromisoformat(DAY)
EARNINGS = date(2026, 10, 1)
BUDGET = Budget(300000, 2, 2, 3)


def series(low, close):
    return [bar(f"2026-08-{i:02}", CODE, low, close) for i in range(11, 21)]


def compute(prices, schedule=EARNINGS, budget=BUDGET):
    review = screen(readjust(prices), NOW, schedule, budget)
    item = money.assess(CODE, DAY, prices, NOW, schedule, review, budget)
    money.verify(item, CODE, DAY, review)
    return item, review


class BudgetReviewTests(unittest.TestCase):
    def test_unit_distinct_from_available_shares(self):
        item, expected = compute(series(98, 114))
        self.assertEqual(item["reason"], "passed")
        self.assertEqual((item["unit"], item["cost"], item["loss"]), (100, 11400, 1600))
        self.assertGreater(expected["shares"], item["unit"])
        self.assertIn("11,400円", money.render(item))
        self.assertNotIn(money.yen(expected["cost"]), money.render(item))
        self.assertEqual(compute(series(1000, 1055))[0]["loss"], 6000)
        self.assertEqual(compute(series(1000, 1055))[0]["reason"], "passed")
        self.assertEqual(compute(series(3000, 3000))[0]["reason"], "passed")

    def test_price_loss_both_and_tick(self):
        for low, close, reason in ((1069, 1131, "risk"), (3100, 3110, "cash"),
                                   (3000, 3500, "both"), (100, 100, "rounding")):
            with self.subTest(reason=reason):
                item, expected = compute(series(low, close))
                self.assertEqual(expected["status"], "outside_budget")
                self.assertEqual(item["reason"], reason)
                self.assertIn(money.LABELS[reason], daily.screen(dict(gate=expected["status"]), {}, {}, item))
                self.assertIn(money.LABELS[reason], money.render(item))
                if reason == "risk":
                    self.assertEqual((item["stop"], item["loss"], item["cap"]), (1064, 6700, 6000))
                if reason == "rounding":
                    self.assertIsNone(item["loss"])

    def test_split_and_window(self):
        prices = [bar("2026-08-10", CODE, 1, 8), *series(200, 210)]
        prices[-1] = bar(DAY, CODE, 109, 110, .5)
        item, _ = compute(prices)
        self.assertEqual((item["low"], item["stop"], item["loss"]), (100, 100, 1000))
        with self.assertRaises(ValueError):
            compute([prices[0], *prices])
        with self.assertRaises(ValueError):
            compute(prices[:-1])

    def test_machine_exclusions_have_no_estimate(self):
        for schedule, size in [(None, BUDGET), (NOW, BUDGET), (EARNINGS, Budget(300000, 2, 0, 3))]:
            item, expected = compute(series(1069, 1131), schedule, size)
            self.assertIsNone(item)
            self.assertEqual(money.render(item), "")
            with self.assertRaises(ValueError):
                money.verify({}, CODE, DAY, expected)
        self.assertIsNone(compute(series(80, 90)[1:])[0])

    def test_mismatched_input(self):
        prices = series(1069, 1131)
        item, expected = compute(prices)
        for code, day, edit in [("99000", DAY, item), (CODE, "2026-08-19", item),
                                (CODE, DAY, dict(item, loss=0)), (CODE, DAY, None)]:
            with self.assertRaises(ValueError):
                money.verify(edit, code, day, expected)
        for code, review in [(CODE, dict(status="passed")), ("99000", expected)]:
            with self.assertRaises(ValueError):
                money.assess(code, DAY, prices, NOW, EARNINGS, review, BUDGET)

    def test_monthly_company_matching(self):
        prices = series(1069, 1131)
        _, review = compute(prices)
        packet = dict(rows={"S01": dict(code=CODE)})
        original = dict(calendar=[p.date for p in prices], packets={DAY: packet})
        item = dict(code=CODE, screen=review, calendar={"next": {"SchDate": EARNINGS.isoformat()}})
        verified = dict(daily={DAY: {"S01": item}})
        market = {b.date: {CODE: b} for b in prices}
        with patch.object(money.team_history, "WINDOW", 10):
            self.assertEqual(money.monthly(verified, original, market)[DAY, "S01"]["loss"], 6700)
            packet["rows"]["S01"]["code"] = "99990"
            with self.assertRaises(ValueError):
                money.monthly(verified, original, market)
