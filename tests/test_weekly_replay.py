import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from swing.backtest import BENCHMARK_CODE
from swing.paper import DayRecord, Pick
from swing.synthetic import make_market
from tests.test_weekly_hypotheses import respond
from weekly_hypotheses import STATES, run
from weekly_replay import actions, allocate, changes_summary, experiment
from weekly_trials import experiment as original


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.days = ["2026-01-09", "2026-01-13", "2026-01-14", "2026-01-19", "2026-02-02"]
        self.picks = [Pick(c, "buy") for c in ("11110", "22220", "33330")]
        self.records = [DayRecord(d, picks=self.picks) for d in self.days]
        self.ranked = {r.date: replace(r, picks=r.picks[::-1]) for r in self.records}
        self.menu = {k: "base" for k in STATES}
        self.menu["loss_miss"] = "both"
        self.weeks = {
            "2026-W02": dict(last=self.days[0], by_code={"11110": -80}, net=-80,
                             opportunities=[dict(reason="現金が足りない", excess=.01)]),
            "2026-W03": dict(last=self.days[2], by_code={"11110": -80, "22220": 100}, net=20,
                             opportunities=[dict(reason="指値未成立", excess=.01)]),
        }

    def test_combine_pause_and_rank_and_reset_after_a_gap(self):
        before = deepcopy(self.records)
        selected, mechanical, trace = allocate(self.records, self.weeks, self.ranked, self.menu)
        self.assertEqual([x["state"] for x in trace], [None, "loss_miss", "offset", None])
        self.assertEqual([x["as_of"] for x in trace], [None, self.days[0], self.days[2], None])
        self.assertEqual([r.picks for r in selected], [self.picks, self.picks[2:0:-1], self.picks[2:0:-1],
                                                     self.picks, self.picks])
        self.assertEqual(mechanical[3].picks, self.picks[1:])
        self.assertEqual(self.records, before)
        self.assertEqual(allocate(self.records[:3], self.weeks, self.ranked, self.menu)[2], trace[:2])

    def test_reject_future_information_and_contradictory_state(self):
        first = self.weeks["2026-W02"]
        for change in (dict(last=self.days[1]), dict(by_code={})):
            self.weeks["2026-W02"] = dict(first, **change)
            with self.assertRaises(ValueError):
                allocate(self.records, self.weeks, self.ranked, self.menu)

    def test_cannot_drop_invalid_or_incomplete_states(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = run(root, "test", "settings", respond, limit=4)
            with self.assertRaises(ValueError):
                actions(first)
            broken = run(root, "test", "settings", lambda m, p: dict(respond(m, p), text="{}"))
            with self.assertRaises(ValueError):
                actions(broken)

    def test_frozen_answers_no_model_or_market_changes(self):
        market = make_market(10, 200)
        bench = market[BENCHMARK_CODE]
        start, end = bench[90].date, bench[-1].date
        runner = Mock(side_effect=respond)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            run(folder, "test", "settings", runner, limit=5)
            result = experiment(market, start, end, folder=folder, paths=5)
            self.assertEqual(experiment(market, start, end, folder=folder, paths=5), result)
            self.assertEqual(runner.call_count, 5)
        base = original(market, start, end, paths=5)
        self.assertEqual(result["accounts"]["base"], base["accounts"]["base"])
        self.assertEqual(result["accounts"]["selected"]["comparison"]["status"], "no_change")
        self.assertEqual(result["selected_changes"]["base"]["orders"]["paths"], 0)
        self.assertEqual(result["reused"], 5)
        self.assertEqual(result["model_calls"], 0)
        self.assertEqual(sum(result["state_weeks"].values()), 5 * len(result["first_path_weeks"]))

    def test_orders_and_fills_can_differ(self):
        result = changes_summary([(2, 0), (0, 0), (3, 1)])
        self.assertEqual(result["orders"], {"days": 2, "paths": 2})
        self.assertEqual(result["fills"], {"days": 0, "paths": 1})
