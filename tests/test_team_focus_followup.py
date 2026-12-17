from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_focus_followup as follow


def fixture():
    days = [(date(2026, 4, 1)+timedelta(days=i)).isoformat() for i in range(6)]
    d = days[0]
    item = dict(強気="T1", 見直す条件="25日線以下", 論点={"B1": "高値更新か"}, 根拠資料={"B1": "高値未満"})
    source = dict(date=days[-1], calendar=days, overlap=[d],
                  packets={d: {"rows": {"S01": {"code": "10000"}}}})
    def choice(k):
        return {"S01": dict(仮説="支持を維持", 重視する懸念=k, 次の確認="T1")}
    turns = {m: {a: {o: choice("留保" if m == "optional" else "B1") for o in follow.trial.ORDERS}
                  for a in follow.trial.ACTORS} for m in follow.optional.MODES}
    topics = {"S01": item}
    rows = follow.optional.inspect(topics, turns)
    answers = {d: dict(rows=rows, answers=turns.pop("optional"))}
    packets = {d: ({}, dict(topics=topics, earlier=turns))}
    issue = dict(choices={a: [False, False, True, True] for a in follow.trial.ACTORS},
                 check="高値更新か", observation="高値未満")
    quality = dict(source=digest(source), daily={d: {"S01": dict(issues={"B1": issue})}})
    periods = {"20": dict(not_due={d: 5}, daily={})}
    for n in (1, 5):
        entry = dict(status="observed", values=[1]+[-1]*(n-1), first=days[1], missing=0)
        case = dict(code="10000", concerns={"B1": entry})
        periods[str(n)] = dict(not_due={}, daily={d: {"S01": case}})
    trace = dict(quality=digest(quality), date=days[-1], horizons=periods)
    return packets, answers, source, trace, quality


class TestFollow(unittest.TestCase):
    def test_duplicate_answers_counted_once_and_not_due(self):
        data = fixture()
        result = follow.combine(*data)
        info = result["summary"]["full"]["optional"]
        self.assertEqual(info["votes"], {"dropped": 4})
        self.assertEqual(info["issues"], 1)
        self.assertEqual(info["groups"]["neither"]["total"], 1)
        self.assertEqual(info["groups"]["any"]["outcomes"],
                         {"1": {"positive": 1}, "5": {"negative_again": 1}, "20": {"not_due": 1}})
        self.assertEqual(result["summary"]["new_dates"]["optional"]["issues"], 0)
        with patch.object(follow, "evaluate", return_value=(result, data[2])):
            self.assertEqual(follow.main(["--from-month", "2026-04-01", "--as-of", "2026-04-06", "--folder", "."]), 0)

    def test_filing_followup_uses_the_same_archive_as_the_input(self):
        packets, answers, source, trace, quality = fixture()
        day = next(iter(packets))
        followup = dict(input=digest(source), source=digest(trace),
                        horizons={h: dict(daily={day: {"S01": {}}}) for h in trace["horizons"]})
        with TemporaryDirectory() as tmp:
            folder, shared = Path(tmp)/"study", Path(tmp)/"shared"
            args = SimpleNamespace(folder=folder, archive=shared, snapshot=date(2026, 4, 8))
            with patch("light_windows.root_dir", return_value=Path(tmp)/"daily"), \
                    patch.object(follow.optional, "inputs", return_value=(folder, packets, {}, source)), \
                    patch.object(follow.optional, "verify", return_value=answers), \
                    patch.object(follow.trial.filing, "load", return_value=("ref", "base")), \
                    patch.object(follow.claims, "evaluate", return_value=(trace, quality)), \
                    patch.object(follow.filings, "evaluate", return_value=followup) as later:
                result, _ = follow.evaluate(args, save=True)
                self.assertEqual(result["follow"], digest(followup))
                later.assert_called_once_with("ref", "base", (shared/"monthly-filings").resolve(),
                                              "2026-04-08", trace)
                self.assertEqual(follow.evaluate(args), (result, source))
                self.assertFalse(shared.exists())

    def test_other_model_keeps_or_checks_the_issue(self):
        packets, answers, *_ = fixture()
        data = packets["2026-04-01"][1]
        turns = dict(data["earlier"], optional=answers["2026-04-01"]["answers"])
        by = turns["optional"]["peer"]["debate"]["S01"]
        by["次の確認"] = "B1"
        r = follow.transition(turns, "S01", "B1", "optional")
        self.assertTrue(r["absent"])
        self.assertFalse(r["neither"])
        by["重視する懸念"] = "B1"
        turns["repeat"]["peer"]["debate"]["S01"]["重視する懸念"] = "留保"
        r = follow.transition(turns, "S01", "B1", "optional")
        self.assertTrue(r["dropped"])
        self.assertFalse(r["absent"])
        self.assertEqual(r["votes"], {"dropped": 3})

    def test_missing_data_disclosures_and_invalid_chain(self):
        r = follow.status(dict(status="observed", values=[None, -1], first=None, missing=1), None, ["a", "b"])
        self.assertEqual(r["state"], "incomplete")
        self.assertEqual(follow.status(dict(status="needs_filing"), dict(role="concern", status="unpublished"),
                                       ["a"])["state"], "filing_unpublished")
        with self.assertRaises(ValueError):
            follow.status(dict(status="needs_filing"), None, ["a"])
        with self.assertRaises(ValueError):
            follow.status(dict(status="observed", values=[1], first="b", missing=0), None, ["a"])
        data = fixture()
        other = deepcopy(data)
        other[2]["date"] = "2026-04-07"
        with self.assertRaises(ValueError):
            follow.combine(*other)
        data[3]["horizons"]["1"]["daily"]["2026-04-01"]["S01"]["code"] = "99990"
        with self.assertRaises(ValueError):
            follow.combine(*data)
