from copy import deepcopy
from dataclasses import replace
import unittest

from swing.forward import digest
import team_monthly_claims as checks
from tests.test_team_hypotheses import history


class ClaimsTest(unittest.TestCase):
    def setUp(self):
        self.bars = history([100]*98 + [120, 110, 130, 90, 90, 90, 90])
        self.calendar = dates = [b.date for b in self.bars]
        self.day = d = dates[99]
        self.market = {b.date: {b.code: b} for b in self.bars}
        self.source = dict(calendar=dates, packets={d: {"rows": {"S01": {"code": "12340"}}}},
                           date=dates[-1], overlap=[d])
        self.records = {d: {"state": "complete", "initial": {"rows": {"S01": {"強気": "T1"}}}}}
        self.issues = {"B1": {"entry": "未選択", "before": True, "after": False}}
        self.quality = dict(source=digest(self.source), trials=digest(self.records),
                            daily={d: {"S01": {"issues": self.issues}}})
        periods = {str(h): dict(not_due={}, daily={d: dict(date=d, first=dates[100], last=dates[99+h],
                                                          companies={"S01": {}})}) for h in (1, 5)}
        self.prices = {"horizons": dict(periods, **{"20": dict(not_due={d: 5}, daily={})})}

    def evaluate(self):
        return checks.audit(self.source, self.records, self.quality, self.prices, self.market)["horizons"]

    def test_hypothesis_and_objection_have_different_paths(self):
        data = self.evaluate()
        self.assertEqual(data["1"]["summary"]["full"]["claims"], {"maintained": 1})
        full = data["5"]["summary"]["full"]
        self.assertEqual(full["claims"], {"review": 1})
        self.assertEqual(full["faded"], full["unselected"])
        self.assertEqual(full["remaining"]["total"], 0)
        self.assertEqual(full["all"]["ever_above"], 1)
        self.assertEqual(full["all"]["last_above"], 0)
        self.assertEqual(full["all"]["last_below"], 1)
        self.assertEqual(data["5"]["summary"]["new_dates"]["companies"], 0)
        self.assertEqual(data["20"]["not_due"], {self.day: 5})
        self.assertEqual(data["20"]["summary"]["full"]["claims"], {})

    def test_future_missing_day_does_not_rewrite_day_one_or_filings(self):
        first = self.evaluate()["1"]
        self.market[self.calendar[102]] = {}
        self.assertEqual(self.evaluate()["1"], first)
        self.issues["F5"] = {"entry": "主な反証", "before": True, "after": True}
        full = self.evaluate()["5"]["summary"]["full"]
        self.assertEqual(full["claims"], {"missing": 1})
        self.assertEqual(full["all"]["states"], {"missing": 1, "needs_filing": 1})
        self.assertEqual(full["remaining"]["states"], {"needs_filing": 1})

    def test_changed_source_date_and_dropped_day_rejected(self):
        old = deepcopy(self.prices)
        self.prices["horizons"]["1"]["daily"][self.day]["first"] = self.day
        with self.assertRaises(ValueError):
            self.evaluate()
        self.prices = old
        self.prices["horizons"]["20"]["not_due"] = {}
        with self.assertRaises(ValueError):
            self.evaluate()
        self.source["overlap"] = []
        with self.assertRaisesRegex(ValueError, "元の候補"):
            self.evaluate()

    def test_changed_company_and_inconsistent_sign_are_rejected(self):
        d = self.calendar[10]
        self.market[d]["12340"] = replace(self.bars[10], code="12350")
        with self.assertRaisesRegex(ValueError, "登録時"):
            self.evaluate()
        self.market[d]["12340"] = self.bars[10]
        self.issues["T1"] = self.issues["B1"]
        with self.assertRaisesRegex(ValueError, "当初"):
            self.evaluate()

    def test_unfinished_day_is_not_a_successful_claim(self):
        self.records[self.day] = dict(state="held")
        self.quality["trials"] = digest(self.records)
        with self.assertRaises(ValueError):
            self.evaluate()
        self.quality["daily"][self.day] = {}
        full = self.evaluate()["1"]["summary"]["full"]
        self.assertEqual(full["claims"], {})
        self.assertEqual((full["companies"], full["days"]), (0, 1))
