from copy import deepcopy
from datetime import date, datetime, timedelta
import unittest
from unittest.mock import patch

from swing.forward import digest
from tests.test_team_forward import clock, market_days, trial
from tests.test_team_prices import bar
import team_forward
import team_price_view as view
import team_prices


class PriceViewTest(unittest.TestCase):
    def setUp(self):
        self.rows = {"S01": {"name": "<alpha>"}, "S02": {"name": "beta"}}
        self.source = dict(date=trial()["date"], report=dict(rows=self.rows))
        self.plan, self.result = dict(model="abc"), dict(logs=[], comparison=dict(rows={
            "S01": {"強気": "B1"}, "S02": {"強気": "留保"}}))
        base = dict(trial(), source=digest(self.source), plan=digest(self.plan), trial=digest(self.result))
        for key in base["rows"]:
            base["rows"][key]["claim"] = self.result["comparison"]["rows"][key]["強気"]
        self.reg = team_forward.registration(base, market_days(), clock().isoformat())
        self.days = self.reg["scheduled"]
        self.timeline = {n: dict(status="not_due", last=self.days[n-1]) for n in team_forward.HORIZONS}

    def output(self):
        return view.section(self.reg, self.timeline, self.rows, clock())

    def measure(self, n, missing=False):
        market = {}
        for code, last in (("12340", 105), ("56780", 97), ("13060", 101)):
            if missing and code == "56780":
                continue
            market[code] = [bar(d, code, 100, last) for d in [self.reg["date"], *self.days[:n]]]
        self.timeline[n] = team_prices.measure(self.reg, n, market)

    def test_no_lookahead_and_no_writes(self):
        original = deepcopy(self.result)
        with patch("team_prices.evaluate", return_value=(self.reg, self.timeline)) as evaluate:
            text = view.build(None, None, self.source, self.plan, self.result, clock())
            self.assertEqual(set(evaluate.call_args.kwargs), {"observe"})
        self.assertEqual(text.count("採点時刻前"), 3)
        self.assertNotIn("0.00%", text)
        for n in (1, 5, 20):
            self.assertIn(self.days[n-1], text)
        self.assertEqual(self.result, original)

    def test_after_first_close_reuses_checked_market(self):
        start = date.fromisoformat(self.reg["date"])
        sample = [bar((start-timedelta(days=d)).isoformat(), "12340", 100, 100) for d in range(98, 0, -1)]
        sample += [bar(self.reg["date"], "12340", 108, 110), bar(self.days[0], "12340", 110, 100)]
        self.measure(1)

        def checked(*args, observe):
            observe(self.reg, 1, {"12340": sample})
            return self.reg, self.timeline

        now = datetime.fromisoformat(self.days[0] + "T18:00:00+09:00")
        with patch("team_prices.evaluate", side_effect=checked):
            text = view.build(None, None, self.source, self.plan, self.result, now)
            self.assertIn("見直し条件に該当", text)
            self.assertIn("主張なし", text)
            self.reg["initial"]["rows"]["S01"]["claim"] = "F2"
            with self.assertRaisesRegex(ValueError, "主張"):
                view.build(None, None, self.source, self.plan, self.result, now)

    def test_separate_selection_from_missing_and_not_yet_due(self):
        self.measure(1)
        self.timeline[5]["status"] = "awaiting_data"
        text = self.output()
        for token in ("&lt;alpha&gt;", "+5.00%", "+4.00ポイント", "-4.00ポイント",
                      "日足の照合待ち", "採点時刻前", "優先なし", "分配金"):
            self.assertIn(token, text)
        self.measure(5, missing=True)
        text = self.output()
        self.assertIn("一部未採点", text)
        self.assertEqual(text.count("1社の資料不足"), 2)
        self.assertNotIn("0.00%", text)
        self.measure(20)
        self.assertIn("20営業日目", self.output())

    def test_reject_wrong_plan_ledger_or_horizon(self):
        for index in range(3):
            args = [self.source, self.plan, self.result]
            args[index] = dict(args[index], late=True)
            with self.assertRaises(ValueError):
                view.verify(self.reg, *args)
        self.measure(1)
        self.timeline[1]["registration"] = "another"
        with self.assertRaises(ValueError):
            self.output()
        self.timeline[1]["last"] = self.days[2]
        with self.assertRaises(ValueError):
            self.output()
        self.timeline.pop(1)
        with self.assertRaises(ValueError):
            self.output()
