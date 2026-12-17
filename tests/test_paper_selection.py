from copy import deepcopy
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import paper_dashboard as dashboard
import paper_selection as sel
from paper_book import balance
from swing.forward import digest
from swing.record_store import save_once
from team_review import Budget
from tests.test_paper import bars

DAY = "2026-01-05"
AT = DAY+"T20:15:00+09:00"
BUDGET = Budget(300000, 2, 1, 3)


class SelectionTest(unittest.TestCase):
    def test_evidence_missing_and_negative(self):
        self.assertEqual(sel.score({"N2": 0, "F5": 0, "B2": 1}), (0, []))
        total, terms = sel.score({"F4": 1, "F2": -1, "R1": 1, "B1": 1, "B2": 1})
        self.assertEqual(total, 2)
        self.assertEqual(sum(t["points"] for t in terms), total)

    def test_cap_ties_and_ineligible(self):
        failed = dict(code="99999", score=100, reason="予定未確認")
        data = [dict(code=str(x), score=2, loss=x//2) for x in range(6)]
        data.append(dict(code="7", score=3, loss=2000))
        first = sel.rank(deepcopy(data)+[failed])
        self.assertEqual(first, sel.rank([failed]+deepcopy(data[::-1])))
        self.assertEqual([i["code"] for i in first if i.get("label")], list("70123"))
        self.assertEqual([i.get("label") for i in first[:5]], [f"S{i:02}" for i in range(1, 6)])
        self.assertIn("6位", first[5]["reason"])
        self.assertNotIn("rank", failed)

    def test_fees_current_cash_and_slot(self):
        def issue(cash=300000, stop=40, active=None):
            return sel.exclude(dict(status="passed", limit=100, stop=stop),
                               balance(cash, active=active), [], BUDGET, "")
        self.assertIn("想定損失", issue())
        self.assertIn("買付額", issue(10000, 99))
        self.assertIn("保有中", issue(active={"code": "A"}))
        self.assertIsNone(issue(stop=41))

    def test_release_unknown_and_too_close(self):
        for status in ("error", "empty", "pending", "invalid", "no_record"):
            plan = dict(status=status)
            label = sel.calendar_label(plan)
            detail = sel.calendar.explain(plan, dict(schedule=label), DAY)
            self.assertEqual(detail["status"], status)
        for scheduled in [None, date(2026, 1, 8)]:
            check = sel.team_review.screen([], date.fromisoformat(DAY), scheduled, BUDGET)
            self.assertTrue(sel.exclude(check, balance(300000), [], BUDGET, scheduled))

    def test_full_pool_and_only_ranked_inputs(self):
        day = bars([(99, 100, 98, 99)])[0].date
        stamp = day+AT[10:]
        companies = [{"code": str(i), "name": "会社"+str(i), "viewpoints": ["trend"],
                      "selected": i == 1} for i in range(1, 4)]
        study = dict(date=day, candidates=companies, usable=4, screen={})
        run = dict(events=[dict(date=day, kind="prices", status="history_shortfall"),
                           dict(date=day, kind="links", status="checked", reviewed=stamp, dates={},
                                disclosures={}, sha256="ok")])
        record = dict(date=day, reviewed=stamp, daily={"status": "observed"},
                      entries=companies, study_sha256=digest(study))
        plans = {c["code"]: dict(status="observed", undecided=[], upcoming=[]) for c in companies}
        for code in ("2", "3"):
            plans[code]["upcoming"] = [dict(SchDate="2030-07-10", PubDate=day, FQName="FY")]
        from dataclasses import replace
        market = {k: [replace(bars([(99, 100, 98, 99)])[0], code=k)] for k in plans}

        def stub(target, result):
            p = patch("paper_selection."+target, return_value=result)
            self.addCleanup(p.stop)
            return p.start()
        stub("light_archive.reference", True)
        stub("light_links.read", record)
        stub("light_news.build", dict(entries={k: {} for k in plans}))
        stub("light_news.summary", {})
        stub("light_dates.attach", plans)
        stub("light_dates.counts", {})
        stub("screen_day", ["trend"])
        passed = dict(status="passed", limit=100, stop=98)
        stub("team_review.screen", None).side_effect = lambda s, d, dt, b: (
            passed if dt else dict(status="unknown_schedule"))
        research = stub("research", None)
        research.side_effect = lambda root, record, e, *args: (
            dict(signals=dict(F2=1 if e["code"] == "3" else -1), screen=passed), [])
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            path = home/"sessions"/day/"inputs"/(day+".json")
            source = sel.freeze(home, path, run, day, study, market, balance(300000), BUDGET)
            self.assertEqual(source["labels"], {"S01": "3", "S02": "2"})
            self.assertEqual(research.call_count, 2)
            self.assertEqual(list(source["report"]["rows"]), ["S01", "S02"])
            row = dict(source=digest(source), date=day, firms={
                label: dict(code=c) for label, c in source["labels"].items()})
            result = dashboard.selection(home, row)
            self.assertEqual(len(result["items"]), 3)
            self.assertIn("次回", result["items"][-1]["calendar"])
            with self.assertRaises(ValueError):
                dashboard.selection(home, dict(row, source="tampered"))
            with self.assertRaises(ValueError):
                dashboard.selection(home, dict(row, firms={}))
            research.reset_mock()
            held = sel.build(home, run, day, study, market, balance(0, active={"code": "X"}), BUDGET)
            self.assertEqual(held["labels"], {})
            research.assert_not_called()
            plans.pop("1")
            with self.assertRaises(ValueError):
                sel.build(home, run, day, study, market, balance(300000), BUDGET)

    def test_comparison_requires_specific_journal(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            old = dict(date=DAY, version=4, stage="light_research", report=dict(day=DAY),
                       budget=vars(BUDGET))
            save_once(home/"sessions"/DAY/"inputs", DAY, dict(old, checksum=digest(old)), indent=2)
            body = dict(date=DAY, original="before", selection=dict(items=[], version=1))
            save_once(home/"comparisons", DAY, dict(body, checksum=digest(body)), indent=2)
            row = dict(date=DAY, source=digest(old), checksum="before")
            self.assertTrue(dashboard.selection(home, row)["comparison"])
            with self.assertRaises(ValueError):
                dashboard.selection(home, dict(row, checksum="after"))
