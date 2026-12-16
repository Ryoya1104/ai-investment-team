from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_anchor as anchor
from tests.test_team_hypotheses import history


def case():
    series = history([100]*99 + [120, 115, 100, 105])
    day = series[99].date
    sessions = [b.date for b in series[100:]]
    claim = anchor.debate.observation("B1", 1)
    link = anchor.debate.observation("B1", -1)
    row = dict(label="S01", original_key="B1", claim=claim, evidence=dict(B1=link))
    items = dict(Q01=row, Q02=deepcopy(row))
    spec = dict(date=day, sessions=sessions, items=digest(items), horizon=3)
    return spec, items, {"S01": "12340"}, {"12340": series}


class AnchorTest(unittest.TestCase):
    def test_breakout_level_and_high_update(self):
        record = anchor.observe(*case())
        self.assertEqual(record["companies"], 1)
        row = record["rows"]["S01"]
        self.assertEqual(row["status"], "recovered")
        self.assertEqual(row["first"], record["sessions"][1])
        self.assertEqual(list(row["daily"].values()), [dict(fixed=v, rolling=-1) for v in (1, 0, 1)])
        stats = anchor.summaries([record])
        self.assertEqual(stats["above_without_new_high"], 1)
        self.assertNotIn("new_high", stats)
        spec, _, _, market = case()
        series = market["12340"]
        series[-1] = replace(series[-1], h=140, c=140)
        out = anchor.movement(series, "12340", spec["date"], spec["sessions"])
        self.assertEqual(out["daily"][series[-1].date], dict(fixed=1, rolling=1))

    def test_splits_and_missing_data(self):
        series = history([100]*99 + [120, 112, 59, 50])
        series[101] = replace(series[101], factor=0.5, exrt="1")
        sessions = [b.date for b in series[100:]]
        day = series[99].date
        out = anchor.movement(series, "12340", day, sessions)
        self.assertEqual(out["first"], sessions[-1])
        self.assertEqual(out["status"], "review")
        self.assertEqual(out["daily"][sessions[-2]], dict(fixed=1, rolling=-1))
        self.assertEqual(anchor.movement(None, "12340", day, sessions)["status"], "missing")
        for bars, code, dates in ((series[1:], "12340", sessions), (series, "23450", sessions),
                                  (series, "12340", []), (series, "12340", sessions[::-1])):
            with self.assertRaises(ValueError):
                anchor.movement(bars, code, day, dates)

    def test_cross_check_with_original_review_and_dates(self):
        spec, items, codes, market = case()
        with self.assertRaises(ValueError):
            anchor.observe(spec, items, codes, {})
        with self.assertRaises(ValueError):
            anchor.observe(spec, items, {"S01": "12340", "S02": "12340"}, market)
        items["Q01"]["evidence"]["B1"] = anchor.debate.observation("B1", 1)
        spec["items"] = digest(items)
        with self.assertRaises(ValueError):
            anchor.observe(spec, items, codes, market)
        spec["items"] = digest({})
        self.assertEqual(anchor.observe(spec, {}, codes, market)["rows"], {})

    def test_save_replay_and_changed_report(self):
        spec, items, codes, market = case()
        args = SimpleNamespace(horizon=3)
        day = spec["date"]
        check = dict(state="complete", protocol=digest(spec), items=items)
        with TemporaryDirectory() as tmp:
            def inputs(args, *, observe):
                observe(spec, items, codes, market)
                return Path(tmp), {day: (spec, items)}, {}
            with patch.object(anchor.run, "inputs", inputs), \
                    patch.object(anchor.run, "conduct", return_value=({day: check}, 0)):
                original = anchor.load(args, save=True)
                self.assertEqual(anchor.load(args), original)
                check["protocol"] = "changed"
                with self.assertRaises(ValueError):
                    anchor.load(args, save=True)
                check["protocol"] = digest(spec)
                check["unmatched"] = True
                with self.assertRaises(ValueError):
                    anchor.load(args, save=True)
