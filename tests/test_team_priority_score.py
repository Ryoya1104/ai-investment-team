from contextlib import redirect_stdout
from copy import deepcopy
from decimal import Decimal as D, localcontext
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_priority_score as score
from tests.test_team_monthly_cash import window


def fixture():
    row, market = window()
    dates = [f"2026-11-{i:02}" for i in (2, 4, 5, 6, 9, 10)]
    market = {dates[int(k)]: value for k, value in market.items()}
    labels = row["codes"]
    rows = {k: dict(code=value) for k, value in labels.items()}
    source = dict(date="2026-11-10", calendar=dates, overlap=["2026-11-02"],
                  packets={"2026-11-02": dict(rows=rows)})
    checks = {k: dict(v, screen={"status": "unknown_schedule" if k == "S03" else "passed"})
              for k, v in rows.items()}
    verified = dict(date="2026-11-10", daily={"2026-11-02": checks})
    choices = {k: dict(評価="追跡", 根拠="T1") for k in labels}
    old = {k: dict(単独=v, 統括=v) for k, v in choices.items()}
    first = dict(single="留保", lead="留保", rows=old, complete=True)
    original = {"2026-11-02": dict(state="complete", date="2026-11-02", initial=first)}
    prior = dict(rows=choices, priority="留保")
    extra = {"2026-11-02": dict(state="complete", date="2026-11-02", turns=dict(dialogue=prior), compared=True)}
    turns = {k: dict(rows=choices, priority="S02") for k in score.PRIORITY}
    turns["single"] = dict(prior, priority="S01")
    turns["questions"] = dict(prior)
    options = dict(single=["S01", "S02", "S04"], lead=["S02", "S04"])
    results = {"2026-11-02": dict(date="2026-11-02", state="complete", turns=turns, available=options)}
    args = (source, verified, original, extra, results, market)
    periods = score.windows(*args)
    runs = {}
    with localcontext() as context:
        context.prec = 38
        for scope, selection in (("full", periods), ("new_dates", {})):
            prior = score.evaluate_scope(selection, market)
            runs[scope] = dict(dates=list(selection), exact=True, runs={
                name: {v: test[k] for k, v in score.TRACK.items()} for name, test in prior["runs"].items()})
    return (*args, dict(date="2026-11-10", primary="forward_5", results=runs))


class ScoreTests(unittest.TestCase):
    def test_arms_overlap_and_no_trade(self):
        report = score.calculate(*fixture())
        self.assertEqual(report["results"]["new_dates"]["dates"], [])
        self.assertEqual(report["results"]["common"]["dates"], ["2026-11-02"])
        batch = report["results"]["full"]["runs"]["forward_5"]
        self.assertEqual(D(batch["single"]["net"]), D("24887.5"))
        self.assertEqual(D(batch["lead"]["net"]), D("-10095"))
        self.assertEqual(D(batch["lead"]["totals"]["etf"]), D("4897.5"))
        self.assertEqual(D(batch["questions"]["net"]), 0)
        self.assertEqual(D(batch["tracked_lead"]["net"]), D("14792.5"))
        self.assertEqual(report["daily"]["2026-11-02"]["groups"]["gated_lead"], ["S01", "S02", "S04"])
        self.assertEqual(report["daily"]["2026-11-02"]["states"]["questions"], "declined")
        delta = report["results"]["full"]["pairs"]["forward_5"]["primary"]
        self.assertEqual(D(delta["net"]), D(batch["dialogue"]["net"]))
        self.assertEqual(report.pop("checksum"), digest(report))

    def test_screening_and_no_options_are_separate(self):
        args = fixture()
        item = args[4]["2026-11-02"]
        item["available"]["lead"] = []
        item["turns"] = {"single": item["turns"]["single"]}
        no_options = score.calculate(*args)
        self.assertEqual(no_options["daily"]["2026-11-02"]["states"]["lead"], "no_options")
        self.assertEqual(no_options["results"]["common"]["dates"], [])
        for r in args[1]["daily"]["2026-11-02"].values():
            r["screen"]["status"] = "near_earnings"
        args[4]["2026-11-02"] = dict(state="not_applicable")
        nothing = score.calculate(*args)
        self.assertEqual(nothing["daily"]["2026-11-02"]["states"]["single"], "screened")
        self.assertFalse(nothing["daily"]["2026-11-02"]["groups"]["gated_single"])

    def test_limit_on_signal_and_opening(self):
        args = fixture()
        row = args[4]["2026-11-02"]
        row["turns"]["single"]["priority"] = "S04"
        args[5]["2026-11-04"]["10020"]["O"] = 2000
        # このテストの価格で当初の追跡3経路を再現する。
        with localcontext() as context:
            context.prec = 38
            old = score.evaluate_scope(score.windows(*args[:-1]), args[5])
        args[-1]["results"]["full"]["runs"] = {
            name: {v: test[k] for k, v in score.TRACK.items()} for name, test in old["runs"].items()}
        batch = score.calculate(*args)["results"]["full"]["runs"]["forward_5"]
        self.assertEqual(batch["lead"]["reasons"], dict(opening=1))
        self.assertEqual(batch["single"]["reasons"], dict(outside=1))
        self.assertEqual(batch["lead"]["unused"], 1)
        self.assertFalse(batch["lead"]["positions"])

    def test_incomplete_records_cannot_be_counted_as_cash(self):
        args = fixture()
        for index, key, value in [(2, "date", "2026-11-04"), (3, "compared", False), (4, "state", "held"),
                                  (4, "turns", {"single": args[4]["2026-11-02"]["turns"]["single"],
                                                "lead": args[4]["2026-11-02"]["turns"]["lead"]})]:
            altered = deepcopy(args)
            altered[index]["2026-11-02"][key] = value
            with self.assertRaises(ValueError):
                score.calculate(*altered)
        args[-1]["results"]["full"]["runs"]["forward_0"]["original"]["net"] = "0"
        with self.assertRaises(ValueError):
            score.calculate(*args)

    def test_missing_dates_and_prices(self):
        args = fixture()
        args[5]["2026-11-06"]["10010"]["C"] = None
        with self.assertRaises(ValueError):
            score.calculate(*args)
        args[0]["calendar"].pop()
        with self.assertRaises(ValueError):
            score.calculate(*args)

    def test_fixed_offline_entry(self):
        source, verified, old, extra, results, market, previous = fixture()
        with TemporaryDirectory() as folder:
            root = Path(folder)/"calendar-review"/"priority"/"2026-11-10"
            plan = dict(calendar=digest(verified), original=digest(old["2026-11-02"]),
                        dialogue=digest(extra["2026-11-02"]),
                        subjects=digest({}))

            def prepare(args, observe):
                observe(old, extra)
                return root, {"2026-11-02": (plan, {})}, {}, verified, source, {}
            args = ["--as-of", "2026-11-30", "--from-month", "2026-01-01", "--snapshot", "2026-11-30",
                    "--folder", folder, "--archive", folder]
            with (redirect_stdout(StringIO()), patch.object(score.trial, "prepare", prepare),
                  patch.object(score.trial, "summarize"),
                  patch.object(score.trial, "conduct", return_value=(results, 0)),
                  patch.object(score, "stored", return_value=previous),
                  patch.object(score.cash.check, "raw_prices", return_value=market)):
                self.assertEqual(score.main(args+["--save"]), 0)
                self.assertEqual(score.main(args), 0)
                plan["original"] = "modified"
                with self.assertRaises(ValueError):
                    score.main(args)
