from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import unittest

from swing.forward import digest
import team_monthly_dates as study
from tests.test_light_dates import plan
from tests.test_light_history import CODE, DAY, START, filing
from tests.test_team_prices import bar


def observed(*rows):
    return dict(code=CODE, received=START.isoformat(), status="observed" if rows else "empty", rows=list(rows))


def date_check(*rows, current=filing()):
    return study.calendar(DAY, CODE, dict(code=CODE, current=current), observed(*rows))


def sample():
    row = dict(code=CODE, name="検査用", research=dict(screen=dict(status="unknown_schedule")))
    days = [(START-timedelta(days=n)).date().isoformat() for n in range(104, -1, -1)]
    packets = {d: dict(date=d, rows={"S01": row}) for d in (days[-5], DAY)}
    data = dict(date=DAY, packets=packets, calendar=days)
    evidence = dict(S01=dict(summary=dict(code=CODE, current=filing())))
    enriched = dict(data, history=digest(data), packets={d: dict(p, evidence=evidence) for d, p in packets.items()})
    market = {d: {CODE: bar(d, CODE, 100, 102)} for d in days}
    return data, enriched, market


class CalendarHistoryTest(unittest.TestCase):
    def test_prior_day_only_and_conflicting_entries(self):
        self.assertEqual(date_check()["status"], "empty")
        future = dict(plan(), PubDate=DAY, SchDate="")
        known = date_check(plan(), future)
        self.assertEqual(known["status"], "known")
        self.assertEqual((known["available"], known["same_day"], known["as_of"]), (1, 1, "2026-03-15"))
        self.assertEqual(known["next"]["SchDate"], "2026-04-28")
        self.assertEqual(date_check(future)["status"], "no_upcoming")
        unset = date_check(plan(), dict(future, PubDate="2026-03-15"))
        self.assertEqual(unset["status"], "undecided")
        self.assertEqual(unset["undecided"][0]["previous"], "2026-04-28")
        for item in (plan(FQName="2Q"), plan(FYE="1231")):
            self.assertEqual(date_check(item)["status"], "period_unconfirmed")
        self.assertEqual(date_check(plan(), plan(FQName="1Q"))["status"], "period_unconfirmed")
        self.assertEqual(date_check(plan(), current=None)["status"], "period_unconfirmed")
        self.assertEqual(date_check(plan(SchDate="2026-03-15"))["status"], "no_upcoming")
        with self.assertRaises(ValueError):
            date_check(plan(), current=filing(DiscDate=DAY, DiscTime="15:30:01"))

    def test_same_code_once_no_backfill(self):
        initial, filings, market = sample()
        before = digest(initial)
        spec = study.plan(initial, filings, DAY)
        self.assertEqual(spec["codes"], [CODE])
        client = Mock()
        client._get.return_value = [plan(PubDate="2026-03-12", SchDate="2026-03-18")]
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            archive = folder/"archive"
            bundle = folder, archive, (initial,), filings, spec
            where = folder/study.NAME, archive, spec, lambda: START
            study.obtain(*where, client)
            study.obtain(*where, client)
            client._get.assert_called_once_with("/fins/earnings-date", {"code": CODE})
            data = study.restore(bundle, save=True, market=market)
            self.assertEqual(digest(initial), before)
            self.assertEqual(data["counts"]["screens"], {"unknown_schedule": 1, "near_earnings": 1})
            self.assertEqual(data["daily"][DAY]["S01"]["calendar"]["status"], "known")
            self.assertEqual(study.restore(bundle, market=market), data)
            with self.assertRaises(ValueError):
                study.obtain(*where, client)
            with patch.object(study, "inputs", return_value=bundle), \
                    patch.object(study.prices, "histories", return_value=market), \
                    patch.object(study.light_windows, "load_client") as load:
                flags = ["--folder", tmp, "--archive", tmp, "--as-of", DAY,
                         "--from-month", "2026-03-01", "--snapshot", DAY]
                self.assertEqual(study.main([*flags, "--check"]), 0)
                self.assertEqual(study.main([*flags, "--inspect"]), 0)
                load.assert_not_called()
            item, = archive.glob("earnings-dates/*/*/*/*.json")
            item.write_text('{"date":"'+DAY+'","checksum":"different"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                study.restore(bundle, market=market)

    def test_original_inputs_and_gaps(self):
        original, enhanced, market = sample()
        spec = study.plan(original, enhanced, DAY)
        inputs = original, enhanced, spec, {CODE: observed(plan())}, "example", market
        first = study.evaluate(*inputs)
        self.assertNotIn("unknown_schedule", first["counts"]["screens"])
        self.assertFalse(first["orders"])
        for kind in ("old", "schedule", "prices"):
            with self.subTest(kind=kind):
                a, b, c, d, e, f = deepcopy(inputs)
                if kind == "old":
                    a["packets"][DAY]["rows"]["S01"]["name"] = "他社"
                if kind == "schedule":
                    d[CODE]["status"] = "error"
                if kind == "prices":
                    f[DAY].pop(CODE)
                with self.assertRaises(ValueError):
                    study.evaluate(a, b, c, d, e, f)
