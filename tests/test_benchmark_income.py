from copy import deepcopy
from dataclasses import replace
import unittest

from dividend_replay import benchmark_income, verified
from swing.backtest import BENCHMARK_CODE
from swing.bars import readjust
from tests.test_candidate_order import fixture


class BenchmarkIncomeTest(unittest.TestCase):
    def setUp(self):
        data, d, _ = fixture()
        self.days = d
        raw = data[BENCHMARK_CODE][-len(d):]
        self.bars = readjust([replace(b, c=2000 if i < 3 else 1050, factor=.5 if i == 3 else 1)
                              for i, b in enumerate(raw)])
        url = "https://example.org/evidence"
        self.cash = dict(start=d[0], end=d[-1], as_of=d[-1], basis="unadjusted_cash", source="架空",
                         coverage={BENCHMARK_CODE: dict(state="confirmed", url=url, note="当時の口数")},
                         payments={BENCHMARK_CODE: [
                             dict(ex_date=d[i], record_date=d[i+1], confirmed_on=d[-1], calendar=url,
                                  source=url, units=100, amount=100 * yen, yen=yen)
                             for i, yen in ((0, 50), (1, 20), (4, 12))]},
                         benchmark_splits=[dict(ex_date=d[3], ratio=2, source=url)])

    def outcome(self, cash=None, bars=None):
        data = self.cash if cash is None else cash
        payments = verified(data, self.days, {BENCHMARK_CODE})
        return benchmark_income(self.bars if bars is None else bars, payments, data)

    def test_distributions_before_and_after_split_ignore_initial_day(self):
        result, evidence = self.outcome()
        self.assertAlmostEqual(result, (1050 * 2 + 20 + 12 * 2) / 2000 - 1)
        self.assertEqual(evidence["income"], 44)
        self.assertEqual([row["units"] for row in evidence["payments"]], [1, 2])
        self.assertAlmostEqual(evidence["price_return"], .05)

    def test_multiple_splits_and_initial_day_in_post_split_units(self):
        bars = self.bars.copy()
        bars[0] = replace(bars[0], factor=.2)
        bars[4] = replace(bars[4], factor=1/3)
        cash = deepcopy(self.cash)
        cash["benchmark_splits"].append(dict(ex_date=self.days[4], ratio=3, source="https://example.org/b"))
        cash["payments"][BENCHMARK_CODE][-1]["ex_date"] = self.days[5]
        _, evidence = self.outcome(cash, readjust(bars))
        self.assertEqual(evidence["final_units"], 6)
        self.assertEqual(evidence["income"], 20 + 12 * 6)

    def test_missing_wrong_or_duplicate_splits_and_merged_dates_fail(self):
        item = self.cash["benchmark_splits"][0]
        for events in ([], [item, item], [dict(item, ratio=3)], [dict(item, ratio=True)],
                       [dict(item, source=None)], [dict(item, ex_date=self.days[0])]):
            with self.assertRaises(ValueError):
                self.outcome(dict(self.cash, benchmark_splits=events))
        for edit in (dict(units=10), dict(units=True), dict(amount=0), dict(source=None),
                     dict(ex_date=self.days[3])):
            cash = deepcopy(self.cash)
            cash["payments"][BENCHMARK_CODE][-1].update(edit)
            with self.assertRaises(ValueError):
                self.outcome(cash)
        bars = [*self.bars[:-1], replace(self.bars[-1], ac=50)]
        with self.assertRaises(ValueError):
            self.outcome(bars=bars)

    def test_original_no_split_format_works_without_new_metadata(self):
        bars = readjust([replace(b, factor=1) for b in self.bars])
        cash = deepcopy(self.cash)
        del cash["benchmark_splits"]
        for row in cash["payments"][BENCHMARK_CODE]:
            del row["units"], row["amount"], row["source"]
        result, metadata = self.outcome(cash, bars)
        self.assertAlmostEqual(result, (1050 + 20 + 12) / 2000 - 1)
        self.assertIsNone(metadata)
