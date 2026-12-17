from copy import deepcopy
import unittest

from swing.forward import digest
import team_opening_check as opening
from tests.test_team_budget_review import CODE, DAY, compute, series
from tests.test_team_prices import bar


FIRST = "2026-08-21"


def fixture(start=94, end=89, factor=1, prior=None):
    prices = prior or series(97, 114)
    item, screen = compute(prices)
    reg = dict(date=DAY, scheduled=[FIRST], initial=dict(rows=dict(S01=dict(code=CODE))))
    status = dict(first=FIRST, last=FIRST, status="measured", companies={"S01": (end/start-1)*100})
    raw = dict(report=dict(rows=dict(S01=dict(research=dict(screen=screen)))))
    markets = {1: (digest(reg), {CODE: prices + [bar(FIRST, CODE, start, end, factor)]})}
    return (dict(horizons={"1": status}), reg), raw, markets, {"S01": item}


class OpeningTests(unittest.TestCase):
    def test_below_stop_separates_both_intervals(self):
        text = opening.sections(*fixture())["S01"]
        for part in ("114円 → 翌始値 94円（-17.54%）", "終値 89円 までは -5.32%",
                     "既に仮の損切り位置 97円 以下", "売れたとは扱いません", "成立は仮定していません"):
            self.assertIn(part, text)
        for value, mark in ((97, "97円 以下"), (98, "上回り"), (114, "上回り"), (115, "超えました")):
            with self.subTest(value=value):
                self.assertIn(mark, opening.sections(*fixture(value))["S01"])

    def test_pending_missing_and_ineligible(self):
        for state in ("not_due", "awaiting_data"):
            bundle, raw, markets, amounts = fixture()
            item = bundle[0]["horizons"]["1"]
            item["status"] = state
            with self.assertRaises(ValueError):
                opening.sections(bundle, raw, {}, amounts)
            item.pop("companies")
            with self.assertRaises(ValueError):
                opening.sections(bundle, raw, markets, amounts)
            self.assertEqual(opening.sections(bundle, raw, {}, amounts), {})
        bundle, raw, markets, amounts = fixture()
        bundle[0]["horizons"]["1"].update(status="partial", companies={"S01": None})
        markets[1][1][CODE] = None
        self.assertIn("日足不足", opening.sections(bundle, raw, markets, amounts)["S01"])
        bundle, raw, markets, amounts = fixture(prior=series(1069, 1131))
        text = opening.sections(bundle, raw, markets, amounts)["S01"]
        self.assertIn("対象外", text)
        self.assertNotIn("1,064円", text)
        _, pending = compute(series(97, 114), schedule=None)
        raw["report"]["rows"]["S01"]["research"]["screen"] = pending
        amounts["S01"] = None
        self.assertIn("対象外", opening.sections(bundle, raw, markets, amounts)["S01"])

    def test_adjustment_changes_gap_only(self):
        text = opening.sections(*fixture(57, 60, .5))["S01"]
        self.assertIn("調整後 57円", text)
        self.assertIn("（+0.00%）", text)
        self.assertIn("+5.26%", text)
        self.assertIn("比較は保留", text)
        self.assertNotIn("97円", text)

    def test_mismatch(self):
        original = fixture()
        for change in (lambda b, r, m, a: b[0]["horizons"]["1"].update(first=DAY),
                       lambda b, r, m, a: b[0]["horizons"]["1"]["companies"].update(S01=2),
                       lambda b, r, m, a: a["S01"].update(stop=99),
                       lambda b, r, m, a: m[1][1][CODE].insert(-1, bar(DAY, CODE, 98, 115)),
                       lambda b, r, m, a: m[1][1][CODE].__setitem__(-2, bar(DAY, CODE, 98, 115)),
                       lambda b, r, m, a: m[1][1][CODE].append(bar("2026-08-24", CODE, 98, 99)),
                       lambda b, r, m, a: m[1][1].update(other=None),
                       lambda b, r, m, a: b[1].update(other=True)):
            values = deepcopy(original)
            change(*values)
            with self.assertRaises(ValueError):
                opening.sections(*values)
