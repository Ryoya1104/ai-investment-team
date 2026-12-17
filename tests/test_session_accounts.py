import json
import tempfile
import unittest
from pathlib import Path

from session_accounts import audit_cash, report, simulate
from session_prices import checked, lock, candidates
from session_judge import compressed
from session_inputs import screen_one
from swing.forward import digest
import paper_trio
from tests.test_paper import bars


def fixture(prices):
    series = bars(prices)
    days = [b.date for b in series]
    market = {b.date:{b.code:vars(b)} for b in series}
    firm = dict(name="試験", code=series[0].code, label="S01", published="2025-01-01",
                evidence="case",screen=dict(status="passed",limit=100,stop=90,width=10,shares=100))
    periods = {day:[firm] for day in days}
    answers = {"case":{"分析":{"評価":"候補"},"統括":{"評価":"見送り"}}}
    return dict(calendar=days,periods=periods), market, answers


class SessionTests(unittest.TestCase):
    def test_independent_carry_and_gap(self):
        pool,market,answers=fixture([(99,103,97,100),(100,104,98,103),(88,93,82,92)])
        for arm in ("rule","single"):
            states=simulate(arm,pool,market,answers)
            self.assertIsNone(states[1]["order"])
            stats=report(states)
            self.assertEqual(stats["trades"],1)
            self.assertAlmostEqual(stats["net"],-1209.4)
            self.assertEqual(stats["orders"][-1]["state"],"次営業日待ち")
            states[-1]["account"]["cash"]+=1
            with self.assertRaises(ValueError):
                audit_cash(states)
        self.assertEqual(report(simulate("lead",pool,market,answers))["submitted"],0)

    def test_touch_and_ending_mark(self):
        values=fixture([(99,103,97,100),(103,105,100,104)])
        baseline=report(simulate("rule",*values))
        self.assertTrue(baseline["active"])
        self.assertEqual(baseline["unrealized"],395)
        self.assertEqual(baseline["trades"],0)
        strict=report(simulate("rule",*values,strict_fill=True))
        self.assertEqual(strict["net"],0)
        self.assertEqual(strict["unfilled"],1)

    def test_missing_quote_or_date_does_not_skip(self):
        pool,market,answers=fixture([(99,103,97,100),(100,104,98,103)])
        market[pool["calendar"][1]]={}
        with self.assertRaises(ValueError):
            simulate("rule",pool,market,answers)
        market.pop(pool["calendar"][1])
        with self.assertRaises(ValueError):
            simulate("rule",pool,market,answers)

    def test_never_use_same_day_calendar_or_late_filing(self):
        d="2026-01-05"
        stock=dict(name="企業",screen=dict(status="passed",limit=100,stop=90,shares=100,width=10),
                   signs={"T1":1})
        future=dict(Code="33330",DiscNo="01",DiscDate=d,DiscTime="20:16:00",DocType="Other")
        early=dict(code="33330",received="2026-01-07T00:00:00+09:00",status="observed")
        plan=dict(Code="33330",PubDate=d,SchDate="2026-02-01",FQName="1Q",FYE="0331")
        status,chosen=screen_one(d,"33330",stock,dict(early,rows=[future]),dict(early,rows=[plan]))
        self.assertIsNone(chosen)
        self.assertEqual(status,"no_upcoming")

    def test_prompt_excludes_identity_and_preserves_schema(self):
        case=dict(signs=dict(T1=1,B3=-1),missing={"news":"no_recent"},gate="passed",name="秘密の会社")
        job=paper_trio.task("analysis",{"S01":case},{"S01":{}})
        packed=compressed(job)
        self.assertEqual(job["schema"],packed["schema"])
        self.assertNotIn("秘密の会社",packed["prompt"])
        self.assertIn("B3",packed["prompt"])
        self.assertIn("5営業日",packed["prompt"])

    def test_calendar_window_and_seal(self):
        self.assertEqual(candidates({"X":[]},{"X"},{}, "2025-01-01"), ({},0))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"once.json"
            lock(path,{"sample":[1]})
            with self.assertRaises(ValueError):
                lock(path,{"sample":[2]})
            path.write_text(json.dumps(dict(content={},checksum=digest(1))))
            with self.assertRaises(ValueError):
                checked(path)

    def test_published_calendar_requires_common_dates_and_checksum(self):
        from paper_dashboard import every_session
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"all-sessions.json"
            self.assertIsNone(every_session(path.parent))
            dates = ["2025-04-01", "2025-04-02"]
            arms = {k:dict(days=[dict(day=d) for d in dates]) for k in paper_trio.ARMS}
            data = dict(first=dates[0], last=dates[1], sessions=2, results=arms)
            lock(path, data)
            self.assertEqual(every_session(path.parent), data)
            arms["lead"]["days"].pop()
            path.write_text(json.dumps(dict(content=data, checksum=digest(data))))
            self.assertTrue(every_session(path.parent)["error"])
