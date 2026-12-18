import csv
import gzip
import hashlib
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import session_earnings_review as earnings
from swing.forward import digest
from tests.test_light_history import filing
from tests.test_light_dates import plan
from tests.test_session_stop_review import archive

CODE = "33330"
OLD = filing(Code=CODE, DiscDate="2025-10-30", DiscNo="1", CurPerType="2Q",
             CurPerEn="2025-09-30", DocType="2QFinancialStatements_Consolidated_JP")
NEW = filing(Code=CODE, DiscDate="2026-01-06", DiscTime="15:30:00", DiscNo="2")
PLAN = plan(Code=CODE, FQName="3Q", PubDate="2025-12-01", SchDate="2026-01-26")
RECEIVED = "2026-12-18T20:00:00+09:00"


def sample(root):
    folder = root/"bulk"
    folder.mkdir()
    hashes = {}
    for kind, start, records in (("summary", 2023, [OLD, NEW]), ("earnings-date", 2024, [PLAN])):
        for year in range(start, 2027):
            for month in range(1, 13):
                tag = f"{year}{month:02}"
                if tag >= "202612":
                    continue
                name = f"{kind}_{tag}.csv.gz"
                stream = StringIO()
                writer = csv.DictWriter(stream, fieldnames=list(records[0]))
                writer.writeheader()
                for r in records:
                    if r.get("DiscDate", r.get("PubDate")).replace("-", "").startswith(tag):
                        writer.writerow(r)
                raw = gzip.compress(stream.getvalue().encode("utf8"))
                (folder/name).write_bytes(raw)
                hashes[f"fins/{kind}/historical/{year}/{name}"] = hashlib.sha256(raw).hexdigest()
    (folder/"hashes.json").write_text(json.dumps(hashes))
    (folder/"catalog.json").write_text(json.dumps(dict(files=hashes)))
    archive(root, archive_sha=digest(hashes), final_order=False)


class EarningsReviewTest(TestCase):
    def test_same_day_schedule_is_hidden_and_correction_is_not_a_second_trade(self):
        later = dict(PLAN, PubDate="2026-01-05", SchDate="2026-01-06")
        known = earnings.schedule("2026-01-05", CODE, [OLD, NEW], [PLAN, later], RECEIVED)
        self.assertEqual(known["SchDate"], PLAN["SchDate"])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample(root)
            report = earnings.run(root)
            for key in ("value", "switch"):
                group = report[key]["groups"]["overnight"]
                self.assertEqual(group["closed"], 1)
                self.assertAlmostEqual(group["shortfall_yen"], 599.7)
                self.assertAlmostEqual(group["realized"], -1209.4)
                trade, = report[key]["orders"]
                self.assertFalse(trade["scheduled_in_window"])
                self.assertEqual(trade["disclosures"][0]["timing"], "overnight")
            next((root/"bulk").glob("summary_*.gz")).write_bytes(b"broken")
            with self.assertRaises(ValueError):
                earnings.run(root)

    def test_weekend_and_exit_open_boundaries(self):
        days = ["2026-01-08", "2026-01-09", "2026-01-13"]
        order = dict(signal=days[0], fill=days[1], sold=days[2], code=CODE)
        records = [dict(NEW, DiscDate=d, DiscTime=t, DiscNo=str(i)) for i, (d, t) in enumerate([
            (days[0], "20:15:00"), (days[0], "20:15:01"), (days[1], "09:00:00"),
            (days[1], "15:29:59"), ("2026-01-11", "10:00:00"), (days[2], "08:59:59"),
            (days[2], "09:00:00"), (days[2], "15:30:00")])]
        events = earnings.events(order, days, records)
        self.assertEqual([e["timing"] for e in events],
                         ["before_entry", "session", "session", "overnight", "overnight", "session"])
        self.assertTrue(all(e["repeat_period"] for e in events))
        self.assertEqual(earnings.events(dict(order, fill=None), days, records), [])

        sold_at_open = dict(order, state="寄り付きで模擬売り")
        self.assertEqual(earnings.events(sold_at_open, days, records), events[:-1])

    def test_repeated_reports_count_the_trade_once(self):
        from tests.test_session_stop_review import example
        pool, quotes, saved = example()
        account = earnings.stops.audit(pool, quotes, saved)
        correction = dict(NEW, DiscTime="17:00:00", DiscNo="4")
        older = dict(OLD, DiscDate="2026-01-06", DiscTime="18:00:00", DiscNo="5")
        reports = {CODE: [OLD, NEW, correction, older]}
        # 期末の注文も当時の予定に照合する。
        last = pool["periods"]["2026-01-07"]
        last[0] = dict(last[0], published="2026-01-06", scheduled="2026-04-28")
        plans = {CODE: [PLAN, plan(Code=CODE, PubDate="2026-01-06")]}
        result = earnings.describe(pool, account, reports, plans, RECEIVED)
        self.assertEqual(result["groups"]["overnight"]["closed"], 1)
        self.assertEqual(result["groups"]["not_filled"]["submitted"], 1)
        events = result["orders"][0]["disclosures"]
        self.assertEqual([e["repeat_period"] for e in events], [False, True, True])
        self.assertAlmostEqual(result["groups"]["overnight"]["realized"], -1209.4)
        pool["periods"]["2026-01-05"][0]["scheduled"] = "2026-01-27"
        with self.assertRaises(ValueError):
            earnings.describe(pool, account, reports, plans, RECEIVED)

    def test_forecast_and_open_holding(self):
        days = ["2026-01-05", "2026-01-06", "2026-01-07"]
        order = dict(signal=days[0], code=CODE, fill=days[1])
        forecast = dict(NEW, DocType="ForecastRevision", DiscNo="3")
        event, = earnings.events(order, days, [forecast, NEW])
        self.assertFalse(event["repeat_period"])
        self.assertEqual(event["timing"], "overnight")
        self.assertEqual(earnings.events(order, days[:-1], [NEW]), [])
