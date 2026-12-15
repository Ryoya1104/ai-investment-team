import copy
import unittest
from dataclasses import replace

from swing.backtest import BENCHMARK_CODE
from swing.paper import DayRecord, Pick
from swing.synthetic import make_market
from weekly_trials import experiment, intraday_path, next_week, paired, strength, summarize


class TrialTest(unittest.TestCase):
    def test_previous_week_only_and_reset(self):
        a, b = Pick("11110", "buy"), Pick("22220", "buy")
        days = ["2026-01-09", "2026-01-12", "2026-01-13", "2026-01-19"]
        recs = [DayRecord(d, picks=[a, b]) for d in days]
        original = copy.deepcopy(recs)
        ranked = {r.date: replace(r, picks=[b, a]) for r in recs}
        weeks = {"2026-W02": dict(by_code={a.code: -10, b.code: 2},
                                  opportunities=[dict(reason="現金が足りない", excess=0.01)]),
                 "2026-W03": dict(by_code={}, opportunities=[dict(reason="指値未成立", excess=0.1)])}
        arms, events = next_week(recs, weeks, ranked)
        self.assertEqual([r.picks for r in arms["pause"]], [[a, b], [b], [b], [a, b]])
        self.assertEqual([r.picks for r in arms["rank"]], [[a, b], [b, a], [b, a], [a, b]])
        self.assertEqual([e["date"] for e in events], days[1:3])
        self.assertEqual(recs, original)

    def test_calendar_gap_and_unrelated_skips(self):
        a, b = Pick("11110", "buy"), Pick("22220", "buy")
        days = ["2025-12-26", "2025-12-29", "2026-01-12"]
        recs = [DayRecord(d, picks=[a, b]) for d in days]
        ranked = {r.date: replace(r, picks=[b, a]) for r in recs}
        weeks = {"2025-W52": dict(by_code={a.code: -1}, opportunities=[
                    dict(reason="日足がない", excess=0.02), dict(reason="持てる数の上限", excess=0)]),
                 "2026-W01": dict(by_code={b.code: -2}, opportunities=[
                    dict(reason="持てる数の上限", excess=0.03)])}
        arms, events = next_week(recs, weeks, ranked)
        self.assertEqual(arms["rank"], recs)
        self.assertEqual([r.picks for r in arms["pause"]], [[a, b], [b], [a, b]])
        self.assertEqual([e["based_on"] for e in events], ["2025-W52"])

    def test_same_day_and_code_do_not_depend_on_query_order(self):
        keys = [(c, d) for c in ("11110", "22220") for d in ("2025-12-26", "2026-01-05")]
        first, second = intraday_path(0), intraday_path(0)
        expected = {k: first(*k) for k in keys}
        second("33330", "2026-01-30")
        self.assertEqual(expected, {k: second(*k) for k in reversed(keys)})
        self.assertNotEqual(expected, {k: intraday_path(1)(*k) for k in keys})

    def test_only_uses_prices_up_to_signal(self):
        data = make_market(2, 100)
        a, b = [Pick(c, "buy") for c in sorted(set(data) - {BENCHMARK_CODE})]
        day = data[a.code][80].date
        recs = [DayRecord(day, picks=[a, b])]
        for p in (a, b):
            data[p.code][60] = replace(data[p.code][60], ac=100)
            data[p.code][80] = replace(data[p.code][80], ac=110)
        self.assertEqual(strength(data, recs)[day].picks, [a, b])
        data[b.code][80] = replace(data[b.code][80], ac=120)
        data[a.code][81] = replace(data[a.code][81], ac=5000)
        self.assertEqual(strength(data, recs)[day].picks, [b, a])

    def test_compare_requires_same_trials_and_fills(self):
        a = dict(trial=0, fills=1, profit=100, drawdown=0.1, changed=0)
        with self.assertRaises(ValueError):
            paired([a], [dict(a, trial=1)])
        with self.assertRaises(ValueError):
            paired([a, a], [a, a])
        self.assertEqual(paired([a], [dict(a, fills=0)])["status"], "no_fills")
        self.assertEqual(paired([a], [a])["status"], "no_change")
        b = dict(a, changed=2, profit=150)
        self.assertEqual(paired([a], [b])["status"], "retest")
        self.assertEqual(paired([a], [dict(b, drawdown=0.2)])["status"], "hold")

    def test_median_of_differences(self):
        def path(values):
            return [dict(trial=i, fills=1, profit=v, drawdown=0, changed=1)
                    for i, v in enumerate(values)]
        result = paired(path([0, 10, 80]), path([15, 0, 80]))
        self.assertEqual(result["delta"], 0)
        self.assertEqual((result["better"], result["tied"], result["worse"]), (1, 1, 1))

    def test_range_and_missing_path(self):
        rows = [dict(trial=i, fills=1, profit=v, drawdown=0, changed=0)
                for i, v in enumerate([-100, 10, 10])]
        missing = rows[:2] + [dict(rows[2], fills=0, profit=0)]
        result = summarize({"base": rows, "pause": missing})
        self.assertEqual(result["base"]["profit_range"], [-100, 10])
        self.assertEqual(result["base"]["losses"], 1)
        self.assertIsNone(result["pause"]["profit_range"])
        self.assertIsNone(result["pause"]["losses"])
        self.assertIsNone(result["pause"]["profit"])
        self.assertEqual(result["pause"]["comparison"], {"status": "no_fills", "missing": 1})

    def test_reproducible(self):
        market = make_market(10, 190)
        days = [b.date for b in market[BENCHMARK_CODE]]
        spec = (market, days[80], days[-1], 4)
        self.assertEqual(experiment(*spec), experiment(*spec))

    def test_extending_history_preserves_earlier_decisions(self):
        market = make_market(30, 250)
        days = [b.date for b in market[BENCHMARK_CODE]]
        early = experiment(market, days[90], days[219], 1)["first_path_changes"]
        late = experiment(market, days[90], days[-1], 1)["first_path_changes"]
        self.assertTrue(early)
        self.assertEqual(early, [row for row in late if row["date"] <= days[219]])
