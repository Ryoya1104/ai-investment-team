import hashlib
import json
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import weekly_trials
from sector_study import alternatives, compare, experiment, load_map, sectors, signals
from swing.backtest import BENCHMARK_CODE
from swing.paper import DayRecord, Pick
from swing.synthetic import make_market
from tests.test_candidate_order import fixture


def doc(codes):
    return dict(as_of="2023-12-31", available_by="2024-02-01", source="https://example.org/industry.pdf",
                sha256=hashlib.sha256(b"source").hexdigest(),
                classifications={c: dict(sector="test", page=1) for c in codes if c != BENCHMARK_CODE})


class SectorTests(unittest.TestCase):
    def test_source_and_coverage_precede_start(self):
        market, days, _ = fixture()
        mapping = doc(market)
        self.assertEqual(len(sectors(mapping, days[0], market)), 3)
        for bad in (dict(available_by=days[0]), dict(as_of="2024-02-02"), dict(source=""),
                    dict(classifications={}), dict(classifications={**mapping["classifications"], BENCHMARK_CODE: {}})):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sectors(dict(mapping, **bad), days[0], market)
        for change in (dict(page=True), dict(page=0), dict(sector=" ")):
            bad = deepcopy(mapping)
            bad["classifications"]["11110"].update(change)
            with self.assertRaises(ValueError):
                sectors(bad, days[0], market)

    def test_map_rejects_source_mismatch_and_duplicate_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            source, mapping = Path(folder) / "source.pdf", Path(folder) / "groups.json"
            data = doc(["11110"])
            mapping.write_text(json.dumps(data), encoding="utf-8")
            source.write_bytes(b"source")
            self.assertEqual(load_map(mapping, source), data)
            source.write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "出典"):
                load_map(mapping, source)
            mapping.write_text('{"a":1, "a":2}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "重複"):
                load_map(mapping, source)

    def test_peers_use_adjusted_twenty_days_excluding_self_and_future(self):
        market, days, rows = fixture()
        groups = sectors(doc(market), days[0], market)
        for code, ratio in (("11110", 0.5), ("22220", 1.1), ("33330", 1.2), (BENCHMARK_CODE, 1.03)):
            series = market[code]
            series[0] = replace(series[0], ac=1)
            series[21] = replace(series[21], ac=series[1].ac * ratio)
        first = signals(market, rows[:1], groups)[0]
        self.assertEqual(first["peers"], ["22220", "33330"])
        self.assertAlmostEqual(first["relative"], .12)
        market["11110"][21] = replace(market["11110"][21], ac=1000)
        market["22220"][22] = replace(market["22220"][22], ac=1)
        self.assertEqual(signals(market, rows[:1], groups)[0], first)
        groups["33330"] = "other"
        self.assertTrue(all(e["relative"] is None for e in signals(market, rows, groups)))
        with self.assertRaises(ValueError):
            signals(market, [replace(rows[0], date=market["11110"][19].date)], groups)
        with self.assertRaises(ValueError):
            signals(market, [replace(rows[0], picks=rows[0].picks[::-1])], groups)

    def test_rank_and_gate_keep_unscored_picks_and_control_counts(self):
        a, b, c, d, e = picks = [Pick(str(i)*4+"0", "buy") for i in range(1, 6)]
        row = DayRecord("2025-03-06", picks=picks.copy())
        scores = dict(zip([p.code for p in picks], [-.1, None, .2, .2, 0.0]))
        rank, gate = alternatives(row, scores)
        self.assertEqual(rank.picks, [c, b, d, e, a])
        self.assertEqual(gate.picks, [b, c, d])
        for i in range(6):
            blind_rank, blind_gate = alternatives(row, scores, i)
            self.assertEqual(blind_rank.picks[1], b)
            self.assertCountEqual(blind_rank.picks, picks)
            self.assertIn(b, blind_gate.picks)
            self.assertEqual(len(blind_gate.picks), 3)
            self.assertEqual(blind_gate.picks, sorted(blind_gate.picks, key=lambda p: p.code))
        self.assertEqual(row.picks, picks)

    def test_paired_replays_count_follow_on_fills_and_missing_entitlements(self):
        market, days, rows = fixture()
        events = signals(market, rows, sectors(doc(market), days[0], market))
        events[1]["relative"] = .2
        result = compare(market, days, rows, events, 4)
        rank = result["accounts"]["rank"]
        self.assertEqual(rank["order_days"], 2)
        self.assertEqual(rank["fill_days"], 2)
        self.assertAlmostEqual(rank["comparison"]["delta"], -75)
        reverted, = result["rank_reversions"]
        self.assertEqual(reverted["date"], days[0])
        self.assertEqual(reverted["remaining"]["status"], "no_change")
        self.assertEqual(reverted["effect"], rank["comparison"])
        self.assertEqual(result["accounts"]["gate"]["comparison"]["status"], "no_fills")
        with self.assertRaisesRegex(ValueError, "11110"):
            compare(market, days, rows, events, 4, {BENCHMARK_CODE: {}})
        with self.assertRaises(ValueError):
            compare(market, days, rows, events, True)

    def test_no_random_difference_when_gate_removes_entire_day(self):
        market, days, rows = fixture()
        events = signals(market, rows, sectors(doc(market), days[0], market))
        events[-1]["relative"] = .2
        gate = compare(market, days, rows, events, 4)["accounts"]["gate"]
        self.assertEqual(gate["days_changed"], 1)
        self.assertEqual(gate["vs_random"]["status"], "no_change")
        self.assertEqual(gate["vs_random_days"], 0)

    def test_baseline_and_cutoff(self):
        market = make_market(9, 180, seed=11)
        dates = market[BENCHMARK_CODE]
        args = market, dates[90].date, dates[-2].date
        result = experiment(*args, mapping=doc(market), paths=4)
        self.assertEqual(result["accounts"]["base"], weekly_trials.experiment(*args, paths=4)["accounts"]["base"])
        dates[-1] = replace(dates[-1], ac=1)
        self.assertEqual(result, experiment(*args, mapping=doc(market), paths=4))
