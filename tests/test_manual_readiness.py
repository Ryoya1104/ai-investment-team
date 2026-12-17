import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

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

    def review(self, short=0, liquid=("10000",)):
        with patch.object(ready, "inspect_market", return_value=({"short": short}, set(liquid))):
            return ready.review(self.home, self.row, self.manual)

    def test_blockers_cannot_be_overridden_by_a_simulated_order(self):
        self.assertEqual(ready.review(self.home, None, self.manual)["state"], "waiting")
        self.assertEqual(ready.review(self.home, self.row, self.manual)["state"], "error")
        self.assertEqual(self.review(1)["state"], "error")
        self.row["stopped"] = True
        self.assertEqual(self.review(1)["state"], "stopped")
        self.manual["blocked"] = True
        self.assertEqual(self.review(1)["state"], "account")
        self.row["mismatch"] = True
        self.assertEqual(self.review(1)["state"], "error")

    def test_reference_only_or_skipped(self):
        self.row["selection"]["comparison"] = True
        self.assertEqual(self.review()["state"], "reference")
        self.row["order"] = None
        self.assertEqual(self.review()["state"], "skip")
        self.row["next"] = self.row["date"]
        self.assertEqual(self.review()["state"], "error")

    def test_estimates_are_aggregate_only(self):
        result = self.review()
        self.assertEqual(result["counts"], dict(lead=1, liquid=1, budget=1, risk=1))
        self.assertNotIn("private", str(result))
        self.assertNotIn("10000", str(result))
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
            report = ready.review(self.home, self.row, self.manual)
            self.assertEqual(report["state"], "stopped")
            m = report["market"]
            self.assertEqual((m["short"], m["empty"], m["absent"], m["both"]), (2, 4, 0, 1))
            for folder in ("bars", "roster", "coverage"):
                path = next((root/folder).glob("*.json"))
                before = path.read_bytes()
                path.write_bytes(before+b" ")
                self.assertEqual(ready.review(self.home, self.row, self.manual)["state"], "error")
                path.write_bytes(before)
            network.assert_not_called()
