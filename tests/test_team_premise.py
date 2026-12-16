import unittest

import team_premise as p


class PremiseTest(unittest.TestCase):
    def setUp(self):
        self.stock = dict(key="B1", claim=p.observation("B1", 1),
                          issues={"T5": dict(before=True, after=False, faded=True, status="below")})
        self.material = {"当初の強気の根拠": self.stock["claim"],
                         "今回の資料": {"資料1": p.observation("T5", -1), "資料2": p.observation("B1", -1)}}
        self.row = dict(material=self.material, expected={"T5": "下回る"})
        self.answers = {a: {b: {m: dict(仮説="支持を維持", 次に重視="留保") for m in p.lead.MODES}
                            for b in p.lead.ORDERS} for a in p.lead.ACTORS}

    def test_current_material_only(self):
        self.assertEqual(p.premise(self.stock, self.row)["state"], "changed")
        for sign, state in [(0, "middle"), (1, "stands")]:
            self.material["今回の資料"]["資料2"] = p.observation("B1", sign)
            self.assertEqual(p.premise(self.stock, self.row)["state"], state)
        del self.material["今回の資料"]["資料2"]
        self.assertEqual(p.premise(self.stock, self.row)["state"], "missing")
        self.material["今回の資料"].update(資料3=p.observation("B1", 0), 資料4=p.observation("B1", -1))
        with self.assertRaises(ValueError):
            p.premise(self.stock, self.row)
        self.stock.update(key="T2")
        with self.assertRaises(ValueError):
            p.premise(self.stock, self.row)

    def test_same_text_and_variable_response(self):
        self.answers["peer"]["base"]["repeat"]["仮説"] = "判断保留"
        self.answers["peer"]["base"]["checked"]["仮説"] = "支持を弱める"
        self.answers["original"]["reverse"]["checked"]["次に重視"] = "T5"
        report = p.one(self.stock, self.row, self.answers)
        self.assertEqual(report["state"], "changed")
        self.assertEqual(report["revisions"]["仮説"], {"unstable": 1, "same": 3})
        self.assertEqual(report["revisions"]["次に重視"], {"same": 3, "shifted": 1})
        self.assertEqual(report["votes"]["checked"]["支持を維持"], 3)
        self.assertEqual(report["issues"]["T5"]["sequence"], "faded")
        self.assertEqual(report["issues"]["T5"]["selected"]["checked"], 1)
        self.answers["peer"]["base"]["checked"]["次に重視"] = "B1"
        with self.assertRaises(ValueError):
            p.one(self.stock, self.row, self.answers)

    def test_one_issue_with_multiple_mentions(self):
        d = "2026-01-01"
        turns = {a: {b: {m: {"S01": dict(仮説="支持を維持", 次に重視="T5")} for m in p.lead.MODES}
                     for b in p.lead.ORDERS} for a in p.lead.ACTORS}
        result = p.analyze({d: ({}, {"S01": self.row})}, {d: dict(turns=turns)},
                           {d: dict(rows={"S01": self.stock})})
        self.assertEqual(result["states"]["changed"]["cases"], 1)
        self.assertEqual(result["states"]["changed"]["支持を維持"], 4)
        self.assertEqual(result["selected"]["faded"]["revisited"], 1)
        self.assertEqual(result["selected"]["faded"]["checked"], 4)
        self.stock["issues"]["T5"]["faded"] = False
        with self.assertRaises(ValueError):
            p.one(self.stock, self.row, self.answers)
