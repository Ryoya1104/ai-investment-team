import unittest

from session_switch import entry, select, verify
from tests.test_session_accounts import fixture


class SwitchTests(unittest.TestCase):
    def setUp(self):
        pool, quotes, answers = fixture([(99,103,97,100), (100,104,98,103), (88,93,82,92)])
        self.days = pool["calendar"]
        self.tape = {d:dict(primary=s,alternate="横ばい") for d,s in zip(self.days,("上昇","下落","横ばい"))}
        answers["case"]["統括"]["評価"] = "候補"
        features = {}
        for d in self.days:
            firms = pool["periods"][d]
            firms.append(dict(firms[0], name="次点", code="22220", label="S02"))
            features[d] = {"33330":dict(checks=dict(value=True,risk=False)),
                           "22220":dict(checks=dict(value=False,risk=True))}
            quotes[d]["22220"] = dict(quotes[d]["33330"],code="22220")
        self.part = self.days,pool["periods"],features,quotes,answers

    def test_condition_applies_only_on_decision(self):
        switched = select(self.part,self.tape)
        rows = switched[1]
        self.assertEqual([[r["code"] for r in rows[d]] for d in self.days],[["33330"],[],["22220"]])
        result = entry.rerun(switched,"all")
        self.assertTrue(result["days"][1]["held"])
        self.assertEqual(result["orders"][0]["fill"],self.days[1])
        self.assertEqual(result["orders"][0]["sell"],88)
        self.assertEqual(result["orders"][1]["code"],"22220")
        verify(result["orders"],self.part[2],self.tape)

    def test_alternate_keeps_original_candidates(self):
        self.assertEqual(select(self.part,self.tape,field="alternate")[1][self.days[0]][0]["code"],"22220")
        self.assertTrue(all(len(t)==2 for t in self.part[1].values()))

    def test_wrong_filter_or_fill_rejected(self):
        for d,c,fill in [(0,"22220",None),(1,"33330",None),(0,"33330",self.days[2])]:
            order = dict(signal=self.days[d],code=c,due=self.days[1],fill=fill)
            with self.assertRaises(ValueError):
                verify([order],self.part[2],self.tape)

    def test_missing_day_stops(self):
        self.tape.pop(self.days[1])
        with self.assertRaises(KeyError):
            select(self.part,self.tape)
