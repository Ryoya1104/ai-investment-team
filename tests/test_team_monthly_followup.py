import unittest

import team_monthly_followup as follow
from tests.test_light_finance import annual, revision
from tests.test_light_history import CODE, filing
from tests.test_light_results import prior

DAY = "2026-02-02"
LAST = "2026-05-15"


def final(**changes):
    return dict(annual(DiscNo="100", DiscDate="2026-05-11",
                       CurFYSt="2025-04-01", CurFYEn="2026-03-31", CurPerSt="2025-04-01",
                       CurPerEn="2026-03-31", Sales="500", OP="50", CFO="9",
                       NxtFYSt="2026-04-01", NxtFYEn="2027-03-31"), **changes)


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.current = filing(OP="8", FOP="110", CFO="-1", MatChgSub="true")

    def check(self, rows, *, key="F1", issues=("F2", "F3", "F5"), last=LAST, tamper=False):
        record = dict(code=CODE, received="2026-06-01T18:00:00+09:00", status="observed",
                      rows=[prior(), annual(), self.current, *rows])
        signals, _, support = follow.filings.observations(DAY, CODE, record)
        if tamper:
            support["available"] += 1
        packet = dict(date=DAY, rows={"S01": dict(code=CODE, research=dict(signals=signals))},
                      evidence={"S01": support})
        pending = dict(status="needs_filing")
        item = dict(code=CODE, key=key, claim=pending, concerns={k: pending for k in issues})
        return follow.review(DAY, last, packet, "S01", item, record)

    def test_new_period_and_its_prior_before_correction(self):
        observed = self.check([final(), final(DiscDate=LAST, DiscNo="101", Sales="800")])
        self.assertEqual(observed["F1"]["test"], "review")
        self.assertEqual(observed["F1"]["sign"], 0)
        self.assertEqual(observed["F2"]["test"], "above")
        self.assertEqual(observed["F3"]["test"], "above")
        self.assertEqual(observed["F5"]["status"], "read_notes")
        self.assertEqual(observed["F1"]["document"]["DiscNo"], "100")

    def test_after_close_and_last_cutoff(self):
        after = revision(DiscDate=DAY, DiscTime="15:30:01", FOP="110")
        data = self.check([after, revision(DiscNo="13")], key="F4")
        self.assertEqual(data["F4"]["test"], "maintained")
        self.assertEqual(data["F4"]["sign"], 0)
        for time, expected in (("15:30:00", "observed"), ("15:30:01", "unpublished")):
            r = self.check([revision(DiscDate=LAST, DiscTime=time)], key="F4")
            self.assertEqual(r["F4"]["status"], expected)
        self.assertEqual(self.check([revision()], key="F4")["F4"]["test"], "review")
        self.assertEqual(self.check([final()], key="F4")["F4"]["status"], "different_year")

    def test_missing_and_incomparable_do_not_become_results(self):
        for r, result in ((final(MatChgSub="true"), "notes"),
                          (final(DocType="FYFinancialStatements_Consolidated_IFRS"), "basis_changed"),
                          (filing(DiscDate="2026-04-28", DiscNo="99"), "same_period")):
            data = self.check([r])
            for key in ("F1", "F2", "F3"):
                self.assertNotIn("test", data[key])
                self.assertEqual(data[key]["status"], result)
        missing = self.check([final(CFO="")])
        self.assertEqual(missing["F3"]["status"], "missing")
        self.assertEqual(missing["F1"]["status"], "observed")
        self.assertEqual(self.check([final()], last="2026-05-08")["F1"]["status"], "unpublished")

    def test_ambiguous_and_changed_inputs(self):
        self.assertEqual(self.check([final(), final(DiscNo="101")])["F3"]["status"], "ambiguous")
        with self.assertRaisesRegex(ValueError, "初回"):
            self.check([], key="F3", issues=())
        with self.assertRaisesRegex(ValueError, "当初"):
            self.check([], tamper=True)
        with self.assertRaisesRegex(ValueError, "期限"):
            self.check([], last="2026-07-01")

    def test_downgrade_and_repeated_forecast_for_same_year(self):
        self.current.update(FOP="40")
        for value, expected in (("35", "not_above"), ("40", "not_above"), ("50", "above")):
            r = self.check([revision(FOP=value)], issues=("F4",))
            self.assertEqual(r["F4"]["test"], expected)
