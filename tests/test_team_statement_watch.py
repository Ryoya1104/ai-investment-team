from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import replace
from datetime import date, timedelta
from io import StringIO
from unittest.mock import patch
import unittest

from swing.forward import digest
import team_statement_watch as watch
from tests.test_team_monthly_followup import annual, CODE, DAY, LAST, filing, final, prior, revision
from tests.test_team_prices import bar


def sequence():
    day = date.fromisoformat(DAY)
    days = [(day+timedelta(days=i)).isoformat() for i in range(-99, 21)]
    closes = [100]*99+[106, 104, 98, 105, 103, 95]+[105]*15
    bars = [bar(d, CODE, c, c) for d, c in zip(days, closes, strict=True)]
    bars[99] = replace(bars[99], l=99)
    return days, bars


def source(*later):
    record = dict(code=CODE, received="2026-06-01T18:00:00+09:00", status="observed",
                  rows=[prior(), annual(), filing(OP="8"), *later])
    _, _, evidence = watch.filings.observations(DAY, CODE, record)
    return record, evidence


def data():
    calendar, bars = sequence()
    rec, item = source()
    target = dict(key="T1", independent=["R1", "R2"], anchors=dict(R1=1, R2=1), statement=True)
    packet = dict(date=DAY, rows=dict(S01=dict(code=CODE)), evidence=dict(S01=item))
    enriched = dict(date=calendar[-1], calendar=calendar, packets={DAY: packet})
    market = {b.date: {CODE: b} for b in bars}
    return {DAY: dict(S01=target)}, enriched, market, {CODE: rec}


class WatchTests(unittest.TestCase):
    def test_anchors_stay_fixed_even_after_split(self):
        days, bars = sequence()
        bars[100] = bar(days[100], CODE, 52, 52, .5)
        bars[101] = bar(days[101], CODE, 50, 50)
        bars[102] = bar(days[102], CODE, 49, 49)
        result = watch.levels(bars[:103], CODE, DAY, days[100:103], dict(R1=1, R2=1))
        for k in ("R1", "R2"):
            self.assertEqual(result[k]["values"], [1, 0, -1])
            self.assertEqual(result[k]["first_not_above"], days[101])
        with self.assertRaises(ValueError):
            watch.levels(bars[:103], CODE, DAY, days[100:103], dict(R1=-1))

    def test_announcement_correction_and_new_actual(self):
        change = revision(DiscDate=DAY, DiscTime="15:30:01", DiscNo="38")
        correction = filing(DiscDate="2026-03-02", DiscNo="49", OP="-30")
        rec, item = source(change, correction, final(), final(DiscNo="101", DiscDate="2026-05-12", OP="-80"))
        early = watch.releases(DAY, "2026-03-03", CODE, rec, item, "T1")
        self.assertEqual(early["categories"], ["guidance"])
        self.assertEqual(early["next"]["status"], "same_period")
        later = watch.releases(DAY, LAST, CODE, rec, item, "T1")
        first = later["next"]
        self.assertEqual(first["document"]["DiscNo"], "100")
        self.assertTrue(first["corrected_before"])
        self.assertEqual(first["status"], "prepared")
        self.assertIn("増加", first["details"]["measures"]["OP"]["fact"])

    def test_multiple_releases_cutoff_and_missing_record(self):
        rows = [final(), final(DiscNo="101")]
        entry, item = source(*rows)
        pair = watch.releases(DAY, LAST, CODE, entry, item, "T1")
        self.assertEqual(pair["next"]["status"], "ambiguous")
        entry, item = source(final(DiscDate=LAST, DiscTime="15:30:01"))
        result = watch.releases(DAY, LAST, CODE, entry, item, "T1")
        self.assertEqual(result["next"]["status"], "unpublished")
        self.assertIsNone(result["first"])
        with self.assertRaises(ValueError):
            watch.releases(DAY, "2026-09-01", CODE, entry, item, "T1")
        with self.assertRaises(ValueError):
            watch.releases(DAY, LAST, CODE, entry, dict(item, available=0), "T1")

    def test_reference_financial_check(self):
        for amount, expected in [("500", "review"), ("650", "maintained")]:
            record, item = source(final(Sales=amount))
            release = watch.releases(DAY, LAST, CODE, record, item, "F1")
            self.assertEqual(release["claim"]["test"], expected)
            self.assertEqual(release["next"]["status"], "prepared")

    def test_horizons_and_absent_prices(self):
        bundle = data()
        rec = watch.audit(*bundle)
        group = rec["daily"][DAY]["S01"]["horizons"]
        self.assertEqual([group[h]["claim"]["status"] for h in ("1", "5", "20")],
                         ["maintained", "review", "recovered"])
        self.assertEqual(len(group["5"]["prices"]["anchors"]["R2"]["values"]), 5)
        self.assertEqual(rec.pop("checksum"), digest(rec))
        bundle[2][bundle[1]["calendar"][-2]].clear()
        end = watch.audit(*bundle)["daily"][DAY]["S01"]["horizons"]["20"]
        self.assertEqual(end["prices"]["status"], "missing")
        self.assertEqual(end["claim"]["status"], "missing")
        self.assertEqual(end["releases"]["next"]["status"], "unpublished")
        bundle[1]["calendar"].pop()
        bundle[1]["date"] = bundle[1]["calendar"][-1]
        self.assertEqual(watch.audit(*bundle)["daily"][DAY]["S01"]["horizons"]["20"]["status"], "not_due")

    def test_combined_target_and_mismatch(self):
        base = dict(cases=dict(S01=dict(gate="passed", signs=dict(T1=1, R2=1))),
                    prior=dict(S01=dict(強気="T1")))
        packet = ({}, {DAY: ({}, base)})
        def args(row):
            return {}, {DAY: (dict(plan=digest({}), subjects=digest(row)), row)}
        a = args(dict(S01_R2=dict(topic="R2", company="S01", claim="T1")))
        b = args(dict(S01=dict(before=dict(強気="T1"))))
        units = watch.select(packet, a, b)[DAY]
        self.assertEqual(units, dict(S01=dict(key="T1", independent=["R2"], statement=True, anchors=dict(R2=1))))
        wrong = deepcopy(a)
        wrong[1][DAY][1]["S01_R2"]["claim"] = "T2"
        with self.assertRaises(ValueError):
            watch.select(packet, wrong, b)

    def test_command(self):
        rec = watch.audit(*data())
        self.assertEqual(watch.summary(rec)["5"]["due"], 1)
        argv = ["--as-of", DAY, "--from-month", "2026-02-01", "--snapshot", "2026-11-12",
                "--folder", "test", "--archive", "test"]
        with patch.object(watch, "evaluate", return_value=rec) as run, redirect_stdout(StringIO()):
            self.assertEqual(watch.main(argv), 0)
            self.assertFalse(run.call_args.kwargs["save"])
