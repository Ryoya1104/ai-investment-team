from dataclasses import replace
import unittest
from unittest.mock import patch

import team_reply_pairs as pairs
from tests.test_team_hypotheses import history


class ReplyTest(unittest.TestCase):
    def setUp(self):
        bars = history([100]*99 + [110, 115, 136, 103])
        bars[99] = replace(bars[99], h=130, l=100)
        bars[100] = replace(bars[100], h=131, l=110)
        bars[101] = replace(bars[101], l=120)
        bars[102] = replace(bars[102], h=116, l=102)
        self.bars = bars
        self.day = bars[99].date
        self.days = [b.date for b in bars[100:]]
        self.code = bars[0].code
        self.original = pairs.path.trace(bars, self.code, self.day, self.days, ["B3"])["B3"]

    def test_breakout_does_not_remove_weak_close(self):
        result = pairs.price_pair(self.bars, self.code, self.day, self.days, "B3", "B1", self.original)
        self.assertEqual(result["weak"], [-1, 1, -1])
        self.assertEqual(result["support"], [-1, 1, -1])
        self.assertEqual(result["original_high"], [1, 1, 1])
        self.assertEqual((result["crossed"], result["lost"]), (self.days[1], self.days[0]))
        self.assertFalse(result["together"])

    def test_signs_and_relationship_reread(self):
        case = dict(signs=dict(B3=-1, B1=1, T3=1))
        self.assertEqual(pairs.support("B3", "限定的・B1", "T1", case), "B1")
        for name, initial in (("B1", "B1"), ("T3", "T1")):
            with self.assertRaises(ValueError):
                pairs.support("B3", "限定的・"+name, initial, case)
        with self.assertRaises(ValueError):
            pairs.support("B3", "限定的・B1", "T1", dict(signs=dict(B3=0, B1=1)))
        with self.assertRaises(ValueError):
            pairs.selection({"S01": dict(issues={"B3": dict(category="限定的", response="指摘を認める")})},
                            {"S01": case})

    def test_mismatch_and_missing(self):
        for bars, code, original in ((self.bars, "00000", self.original),
                                     (self.bars, self.code, dict(self.original, values=[-1]*3))):
            with self.assertRaises(ValueError):
                pairs.price_pair(bars, code, self.day, self.days, "B3", "B1", original)
        self.assertEqual(pairs.price_pair(None, self.code, self.day, self.days, "B3", "B1",
                                         dict(status="missing")), dict(status="missing"))

    def test_days_and_partial_disclosures_are_separate(self):
        original = dict(role="concern", status="notes")
        latest = dict(role="claim", status="observed")
        state = dict(concerns={"F2": dict(status="needs_filing")})
        with patch.object(pairs.follow, "review", return_value={"F2": original, "F4": latest}) as run:
            result = pairs.financial_pair("d", "next", {}, "S01", state, {}, "F2", "F4", original)
            self.assertEqual(run.call_args.args[4]["key"], "F4")
            self.assertFalse(result["comparable"])
            with self.assertRaises(ValueError):
                pairs.financial_pair("d", "next", {}, "S01", state, {}, "F2", "F4", {})
        row = dict(day="d", label="S01")
        observed = dict(status="observed", weak=[-1], support=[1], crossed=None, lost=None, together=True)
        tally = pairs.summarize([dict(row, outcome=x) for x in (observed, result, dict(status="not_due"))])
        self.assertEqual(tally["counts"], dict(observed=1, filing=1, not_due=1))
        self.assertEqual(tally["grid"], {"-1,1": 1})
        self.assertEqual((tally["companies"], tally["together"]), (1, 1))
