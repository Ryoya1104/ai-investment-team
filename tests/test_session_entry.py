import unittest
from dataclasses import replace

import session_entry as entry
from session_features import observation, ratios
from tests.test_paper import bars
from tests.test_session_accounts import fixture


class EntryTests(unittest.TestCase):
    def test_day_25_and_split(self):
        raw = bars([(200, 201, 199, 200)]*24+[(100, 101, 99, 100)], {24:0.5})
        values = [replace(b, date=f"2026-01-{i+1:02d}") for i,b in enumerate(raw)]
        window = [b.date for b in values]
        measures = ratios(values, window)
        self.assertEqual(measures["ma"], 0)
        self.assertEqual(measures["five"], 0)
        self.assertEqual(measures["volume"], 0.5)
        with self.assertRaises(ValueError):
            ratios(values, window[:-1]+["2026-01-26"])

    def test_missing_is_not_negative_and_cutoffs_include_equal(self):
        stock = dict(ma=3, day=2, five=0, volume=1, range=1, value=100)
        row = dict(published="2025-10-15", scheduled="2026-01-13", score=6, rank=1,
                   screen=dict(limit=100, stop=97))
        checks = observation("2026-01-05", row, {"F1":1}, stock, stock)["checks"]
        self.assertTrue(all(checks[k] for k in ("risk","score","value","earn","ma","day")))
        self.assertIsNone(checks["growth"])
        self.assertIsNone(checks["F2"])
        self.assertFalse(checks["relative"])
        with self.assertRaises(ValueError):
            observation("2026-01-05", dict(row, published="2026-01-05"), {}, stock, stock)

    def test_choice_and_rejection(self):
        row = dict(net=2300, no_best=500, higher=100, trades=15)
        options = dict(all=dict(net=-900), a=row, b=dict(row, no_best=600), c=dict(row,trades=14))
        self.assertEqual(entry.choose(options), "b")
        self.assertIsNone(entry.choose(dict(all=options["all"], a=dict(row,no_best=0), b=dict(row,higher=0))))

    def test_cutoff_removes_unseen_outcome(self):
        pool, quotes, answers = fixture([(99,103,97,100), (90,92,89,91)])
        days = ["2025-12-30","2026-01-05"]
        inputs = (days,dict.fromkeys(days, []),dict.fromkeys(days, {}),dict(zip(days,quotes.values())),answers)
        early, late = (entry.interval(inputs, flag) for flag in (True, False))
        self.assertEqual(list(early[3]), days[:1])
        self.assertEqual(list(late[1]), days[1:])

    def test_locked_final_day_and_following_exit(self):
        pool, quotes, answers = fixture([(100,104,98,100)]*5+[(80,80,80,80),(78,85,77,82)])
        inputs = (pool["calendar"],pool["periods"],{},quotes,answers)
        report = entry.rerun(inputs,"all","rule")
        self.assertTrue(report["days"][-2]["held"])
        self.assertEqual(report["orders"][0]["sell"],78)
        self.assertEqual(report["trades"],1)

    def test_filter_promotes_second_and_preserves_precedence(self):
        pool, quotes, answers = fixture([(99,103,97,100), (100,104,99,103)])
        features = {}
        for d, firms in pool["periods"].items():
            firms.append(dict(firms[0], label="S02", code="22220", name="次点"))
            quotes[d]["22220"] = dict(quotes[d]["33330"],code="22220")
            features[d] = {k:dict(checks={"value":v}) for k,v in (("33330",False),("22220",True))}
        inputs = (pool["calendar"],pool["periods"],features,quotes,answers)
        self.assertEqual(entry.rerun(inputs,"value","single")["orders"][0]["name"], "次点")
        self.assertEqual(entry.rerun(inputs,"all","single")["orders"][0]["name"], "試験")
