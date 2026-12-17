import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from team_forward import SPAN
import light_schedule
import manual_readiness as ready
from tests.test_light_schedule import Demo


class ManualReadinessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)/"paper-light"
        self.manual = dict(cap=100000, one=1000, total=5000, shares=100, realized=0, blocked=False)
        self.row = dict(date="2026-01-05", next="2026-01-06", stopped=False,
                        order={"code": "private"}, selection={"comparison": False},
                        firms={"A": dict(code="10000", screen=dict(status="passed", limit=1000, stop=990))},
                        review={"rows": {"A": {"統括": {"評価": "候補"}}}})
        self.at = ready.moment("2026-01-06", 8)
        self.row.update(calls=3, cap=3, recorded=ready.moment(self.row["date"], 21).isoformat())
        self.row["review"]["cutoff"] = ready.moment(self.row["date"], 20, 15).isoformat()
        self.row["review"]["rows"]["A"]["反証"] = {"評価": "懸念"}
        self.row["selection"]["items"] = [dict(code="10000", name="架空", rank=1, label="A")]
        self.row["firms"]["A"].update(name="架空", schedule="2026-01-15")
        self.row["firms"]["A"]["screen"]["width"] = 10
        start = self.at.date()-timedelta(days=1)
        days = [start+timedelta(days=n) for n in range(SPAN+1)]
        calendar = dict(date=self.row["date"], sessions=[
            dict(Date=d.isoformat(), HolDiv=int(d.weekday()<5)) for d in days])
        self.calendar = self.home/"calendar"/"2026-01-05.json"
        self.calendar.parent.mkdir(parents=True)
        self.calendar.write_text(json.dumps(dict(calendar, checksum=ready.digest(calendar))), encoding="utf8")

    def review(self, short=0, liquid=("10000",), total=10, continuous=9):
        market = dict(short=short, liquid=total, continuous=continuous)
        with patch.object(ready, "inspect_market", return_value=(market, set(liquid))):
            return ready.review(self.home, self.row, self.manual, self.at)

    def test_market_outside_target_no_longer_blocks_but_audit_still_required(self):
        self.assertEqual(ready.review(self.home, None, self.manual, self.at)["state"], "waiting")
        self.assertEqual(ready.review(self.home, self.row, self.manual, self.at)["state"], "error")
        self.assertEqual(self.review(1)["state"], "error")
        self.row["stopped"] = True
        self.row["order"] = None
        self.assertEqual(self.review(78, total=1545, continuous=1521)["state"], "fees")
        self.assertEqual(self.review(1, continuous=8)["state"], "stopped")
        self.assertEqual(self.review(1, total=0, continuous=0)["state"], "stopped")
        self.assertFalse(ready.coverage_ok(10001, 9000))
        self.assertTrue(ready.coverage_ok(10, 9))
        self.manual["blocked"] = True
        self.assertEqual(self.review(1)["state"], "account")
        self.row["mismatch"] = True
        self.assertEqual(self.review(1)["state"], "error")

    def test_reference_only_or_skipped(self):
        self.row["selection"]["comparison"] = True
        self.assertEqual(self.review()["state"], "reference")
        self.row["selection"]["comparison"] = False
        self.row["review"] = None
        self.assertEqual(self.review()["state"], "unreviewed")
        self.row["next"] = self.row["date"]
        self.assertEqual(self.review()["state"], "error")

    def test_pending_duplicate_expired_and_changed_calendar(self):
        self.manual["last"] = self.row["next"]
        self.assertEqual(self.review()["state"], "account")
        del self.manual["last"]
        self.calendar.write_text("{}", encoding="utf8")
        self.assertEqual(self.review()["state"], "error")
        self.at = ready.moment(self.row["next"], 9)
        self.assertEqual(self.review()["state"], "expired")

    def test_review_integrity_and_highest_eligible_rank(self):
        self.row["selection"]["items"].append(dict(rank=2, label="B", code="20000", name="別会社"))
        self.row["firms"]["B"] = dict(self.row["firms"]["A"], code="20000", name="別会社")
        votes = self.row["review"]["rows"]
        votes["B"] = votes["A"]
        self.assertEqual(self.review(liquid=["20000"])["candidate"]["code"], "2000")
        self.assertEqual(self.review(liquid=["10000", "20000"])["candidate"]["code"], "1000")
        votes["A"]["反証"]["評価"] = "重大"
        self.assertEqual(self.review()["state"], "error")
        votes["A"]["反証"]["評価"] = "懸念"
        self.row["firms"]["A"]["schedule"] = "2026-01-08"
        self.assertEqual(self.review()["state"], "error")
        self.row["selection"]["items"].reverse()
        self.assertEqual(self.review()["state"], "error")

    def test_dry_run_stops_on_unknown_state_or_unprotected_holding(self):
        import manual_check as book
        path = book.location(self.home)
        book.initialize(path)
        version = ""
        events = [("pending", "", ""), ("alert", "", ""), ("buy", "500", "55"), ("alert", "", "")]
        with patch("urllib.request.urlopen") as network:
            for action, price, fee in events:
                event = dict(action=action, code="1000", price=price, fee=fee,
                             day=self.row["date"], until="")
                version = book.append(path, self.row["next"], version, event)["version"]
                self.manual = book.summary(self.home, self.at)
                self.assertEqual(self.review()["state"], "account")
                self.assertNotIn("candidate", self.review())
                with self.assertRaises(ValueError):
                    book.append(path, self.row["next"], version,
                                dict(event, action="pending", day=self.row["next"], price="", fee=""))
            self.assertEqual(self.manual["count"], 4)
            network.assert_not_called()

    def test_evening_card_uses_verified_trading_dates(self):
        self.at = ready.moment(self.row["date"], 21, 5)
        data = json.loads(self.calendar.read_text(encoding="utf8"))
        data.pop("checksum")
        for d in data["sessions"]:
            if d["Date"] == "2026-01-12":
                d["HolDiv"] = 0
        self.calendar.write_text(json.dumps(dict(data, checksum=ready.digest(data))), encoding="utf8")
        result = self.review()
        self.assertEqual(result["target"], "2026-01-06")
        card = result["candidate"]
        self.assertEqual(card["paperEnd"], "2026-01-13")
        self.assertNotIn("until", card)
        self.assertEqual(card["trailStart"], card["stop"]+card["width"])
        self.assertEqual(card["trailStart"], 1000)
        self.at = ready.moment("2026-01-06", 9)
        self.assertNotIn("candidate", self.review())

    def test_evening_card_stops_if_trailing_price_requires_rounding(self):
        self.row["firms"]["A"]["screen"]["width"] = 10.5
        self.assertEqual(self.review()["state"], "error")
        self.assertNotIn("candidate", self.review())

    def test_read_only_card_and_loss_limits(self):
        result = self.review()
        self.assertEqual(result["counts"], dict(lead=1, liquid=1, budget=1, risk=1))
        self.assertNotIn("private", str(result))
        self.assertEqual(result["candidate"]["gross"], 100000)
        self.assertEqual(result["candidate"]["loss"], 1000)
        self.assertEqual(result["state"], "fees")
        self.assertIsNone(self.review(liquid=())["candidate"])
        self.assertEqual(self.review(liquid=())["counts"]["liquid"], 0)
        self.manual["realized"] = -1
        self.assertEqual(self.review()["counts"]["budget"], 0)
        self.row["firms"]["A"]["screen"].update(limit=500, stop=489.99)
        self.assertEqual(self.review()["counts"]["risk"], 0)
        self.row["firms"]["A"]["screen"].update(stop=490)
        self.manual["realized"] = -4000.01
        self.assertEqual(self.review()["counts"]["risk"], 0)
        self.row["review"]["rows"]["A"]["統括"]["評価"] = "保留"
        self.assertEqual(self.review()["counts"]["lead"], 0)

    def test_full_history_overlap_and_tampering(self):
        demo = Demo()
        root = self.home.parent/"jquants-light"
        days = list(demo.dates)
        original = demo._get

        def response(path, params):
            rows = original(path, params)
            d = params.get("date")
            if d == days[0] and (path.endswith("/daily") or path.endswith("/master")):
                rows.pop(0)
            if path.endswith("/daily") and d in days[1:5]:
                rows[0].update(dict.fromkeys(ready.light_day.FIELDS))
                rows[days.index(d)].update(dict.fromkeys(ready.light_day.FIELDS))
            return rows

        with patch.object(demo, "_get", side_effect=response):
            light_schedule.run(demo, root, demo.now.date(), clock=lambda: demo.now, min_stocks=29)
        self.row.update(date=days[-1], next=(demo.now.date()+timedelta(days=1)).isoformat(), stopped=True)
        with patch("urllib.request.urlopen") as network:
            self.at = ready.moment(self.row["next"], 8)
            report = ready.review(self.home, self.row, self.manual, self.at)
            self.assertNotIn("candidate", report)
            m = report["market"]
            self.assertEqual((m["short"], m["empty"], m["absent"], m["both"]), (2, 4, 0, 1))
            for folder in ("bars", "roster", "coverage"):
                path = next((root/folder).glob("*.json"))
                before = path.read_bytes()
                path.write_bytes(before+b" ")
                self.assertEqual(ready.review(self.home, self.row, self.manual, self.at)["state"], "error")
                path.write_bytes(before)
            network.assert_not_called()
