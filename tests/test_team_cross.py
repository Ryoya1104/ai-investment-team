import json
import unittest
from copy import deepcopy

import team_cross as cross
import team_exchange as ex
from team_examples import fictional
from tests.test_team_exchange import Script


class CrossTest(unittest.TestCase):
    def setUp(self):
        self.cases = ex.public_cases(fictional())
        self.base = dict(comparison=ex.review(self.cases, Script(), probe=True))
        self.records = cross.targets(self.cases, self.base, {})

    def test_holds_are_not_padded_and_other_issues_remain(self):
        self.assertNotIn("S02", self.records)
        self.assertNotIn("S06", self.records)
        self.assertNotIn("F2", self.records["S04"]["論点"])
        self.assertIn("F3", self.records["S03"]["論点"])
        self.assertIn("F1", self.records["S03"]["論点"])
        self.assertIn("T2", self.records["S03"]["論点"])
        self.assertNotIn("F2", self.records["S03"]["論点"])
        self.assertEqual(cross.study({}, {}, {}, None)["state"], "not_applicable")

    def test_flags_and_replies_are_scoped(self):
        notes = {label: ["SigChgInC"] if label == "S08" else [] for label in self.cases}
        data = cross.targets(self.cases, self.base, notes)
        self.assertIn("連結範囲", data["S08"]["根拠資料"]["F5"])
        before = deepcopy(self.base)
        script = Script()
        extra = cross.study(self.cases, data, self.base, script)
        self.assertEqual(self.base, before)
        self.assertEqual(extra["state"], "complete")
        self.assertEqual(extra["counts"]["issues"], extra["counts"]["answered"])
        self.assertGreater(extra["counts"]["issues"], extra["counts"]["original"])
        self.assertEqual(script.jobs["first"]["prompt"], script.jobs["again"]["prompt"])
        self.assertEqual(script.jobs["first"]["schema"], script.jobs["again"]["schema"])
        for stage in ("first", "reverse", "again", "responses", "follow"):
            self.assertNotIn("単独が優先", script.jobs[stage]["prompt"])
            self.assertNotIn("銘柄名", script.jobs[stage]["prompt"])
            self.assertNotIn("SigChgInC", script.jobs[stage]["prompt"])
        order = [script.jobs[n]["schema"]["properties"]["S03"]["required"] for n in ("first", "reverse")]
        self.assertEqual(order[0], order[1][::-1])
        choices = script.jobs["responses"]["schema"]["properties"]
        self.assertEqual(choices["S08"]["properties"]["F5"]["enum"], [cross.RECOGNIZE, cross.HOLD])
        self.assertNotIn(cross.BUFFER + "B1", choices["S01"]["properties"]["F2"]["enum"])
        del notes["S08"]
        with self.assertRaises(ValueError):
            cross.targets(self.cases, self.base, notes)

    def test_missing_one_judgment_holds_that_case(self):
        def omit(response):
            del response["S01"]["F2"]
            return json.dumps(response)
        script = Script({"reverse": omit})
        result = cross.study(self.cases, self.records, self.base, script)
        self.assertEqual(result["state"], "held")
        self.assertIsNone(result["rows"]["S01"]["issues"]["F2"]["varied"])
        self.assertNotIn("S01", script.jobs["responses"]["schema"]["properties"])
        self.assertIn("S03", script.jobs["responses"]["schema"]["properties"])
        self.assertIsNone(result["rows"]["S01"]["next"])

    def test_same_order_variation_preserved(self):
        def alternate(response):
            response["S01"]["F2"] = cross.GRADES[-1]
            return json.dumps(response)
        script = Script({"again": alternate})
        result = cross.study(self.cases, self.records, self.base, script)
        self.assertEqual(result["counts"]["varied"], 1)
        self.assertEqual(result["counts"]["within"], 1)
        self.assertIn(cross.GRADES[-1], script.jobs["responses"]["prompt"])
