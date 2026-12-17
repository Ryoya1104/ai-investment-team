from copy import deepcopy
import json
import unittest

from swing.forward import digest
import team_context_questions as test
from tests.test_team_reply_questions import fixture, run


class ContextQuestionTests(unittest.TestCase):
    def test_same_choices_and_original_inputs(self):
        tasks, subjects, result = run()
        origin = deepcopy(subjects)
        result["logs"] = [dict(actor=a, name=s, request=digest(v)) for (a, s), v in tasks.items()]
        _, rows = fixture()
        numbers = {"S01": dict(code=rows["S01"]["code"], revised="-0.16", move=1, secret="非公開")}
        expanded, selected = test.augment(subjects, rows, numbers)
        self.assertEqual(selected, ["S01"])
        self.assertEqual(origin, subjects)
        test.verify(expanded, result)
        note = expanded["S01"]["当日についての補足"]
        self.assertIn("低下", note["仮定（実績とは別）"])
        for phrase in ("非公開", "0.16", rows["S01"]["code"]):
            self.assertNotIn(phrase, json.dumps(expanded, ensure_ascii=False))
        result["logs"][0]["request"] = "wrong"
        with self.assertRaises(ValueError):
            test.verify(expanded, result)
        numbers["S01"]["code"] = "wrong"
        with self.assertRaises(ValueError):
            test.augment(subjects, rows, numbers)

    def test_no_extra_weakness_when_not_applicable(self):
        record = dict(主張={"F2": ""}, 指摘={"F3": ""}, 反論候補={})
        self.assertEqual(test.notes(record, {}), {})
        record["指摘"] = {"T5": ""}
        numbers = dict(move=-1, other19=dict(ratio="0.95"))
        phrase = str(test.notes(record, numbers))
        self.assertIn("下落", phrase)
        self.assertIn("下回る", phrase)
        self.assertNotIn("仮定", phrase)
        numbers.update(move=0, other19=dict(ratio=None))
        phrase = str(test.notes(record, numbers))
        self.assertIn("変わらず", phrase)
        self.assertIn("比較できない", phrase)

    def test_agreement_and_variation_are_not_merged(self):
        same = ["a", "a", "a"]
        self.assertEqual(test.comparison(same, same), "same")
        self.assertEqual(test.comparison(same, ["b"]*3), "changed")
        self.assertEqual(test.comparison(same, ["b", "a", "b"]), "varied")
        self.assertEqual(test.comparison(["a", "b", "b"], ["b"]*3), "varied")
        with self.assertRaises(ValueError):
            test.comparison(same, [])
        _, _, old = run()
        result = deepcopy(old)
        result["rounds"]["exchange"]["original"]["S01"]["見方"] = test.questions.WEIGH[2]
        report = test.counts(test.inspect(["S01"], old, result))
        self.assertEqual(report["independent"]["見方"]["same"], 2)
        self.assertEqual(report["final_difference"], 1)
        self.assertEqual(report["partner_difference"], 2)
