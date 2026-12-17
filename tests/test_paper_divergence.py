from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import paper_book as book
import paper_divergence as analysis
from tests.test_paper_daily import FIRM, FIRST
from tests.test_paper_weekly import DAYS, journal


def choices(single="候補", lead="候補"):
    return {"S01": dict(FIRM, analysis=single, assessment=lead, challenge="該当なし")}


class DivergenceTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def test_initial_rejection_then_occupied_slot_and_same_day_exit(self):
        journal(self.home, [FIRST, (98, 106, 97, 104), (95, 101, 89, 92)],
                [{"single"}, {"lead"}, set()],
                firms=[choices(lead="見送り"), choices(), {}])
        with redirect_stdout(StringIO()) as output:
            analysis.main(["--home", str(self.home), "--start", DAYS[0]])
        report = json.loads(output.getvalue())
        a, b, c = report["days"]
        self.assertEqual(a["changed_labels"], ["S01"])
        self.assertEqual(a["effect"], "selection")
        self.assertEqual(a["single"]["status"], "closed")
        self.assertEqual(a["single"]["through"], DAYS[2])
        self.assertEqual(b["effect"], "account")
        self.assertEqual(b["single"]["held_from"], DAYS[0])
        self.assertEqual(b["lead"]["status"], "closed")
        self.assertEqual(b["changed_labels"], [])
        self.assertIsNone(c["changed_labels"])
        self.assertAlmostEqual(a["delta_yen"] + b["delta_yen"], report["lead_minus_single"])
        self.assertEqual(report["order_differences"], 2)
        self.assertEqual(report["by_effect"]["account"]["delta_yen"], b["delta_yen"])
        self.assertEqual(report["by_effect"]["unreviewed"]["days"], 1)

    def test_unfilled_and_pending_do_not_count_as_fills(self):
        journal(self.home, [FIRST, (110, 115, 101, 109)], [{"single"}, {"lead"}],
                firms=[choices(lead="保留"), choices(single="保留")])
        result = analysis.inspect(self.home, DAYS[0])
        a, b = result["days"]
        self.assertEqual(a["single"]["status"], "unfilled")
        self.assertEqual(b["lead"]["status"], "pending")
        self.assertIsNone(b["delta_yen"])
        self.assertEqual(result["fill_differences"], 0)
        self.assertEqual(result["lead_minus_single"], 0)

    def test_open_position_uses_mark_only_once(self):
        journal(self.home, [FIRST, (98, 106, 97, 104), (101, 105, 100, 102)],
                [{"lead"}, set(), set()], firms=[choices(single="保留"), {}, {}])
        result = analysis.inspect(self.home, DAYS[0])
        first = result["days"][0]
        self.assertEqual(first["lead"]["status"], "open")
        self.assertAlmostEqual(first["delta_yen"], 395.1)
        self.assertEqual(result["fill_differences"], 1)
        self.assertAlmostEqual(result["lead_minus_single"], 395.1)

    def test_agreement_on_first_candidate_and_expired_day(self):
        firms = choices()
        firms["S02"] = dict(choices(lead="見送り")["S01"], code="22220")
        journal(self.home, [FIRST], [{"single", "lead"}], firms=[firms])
        rows = book.history(self.home, DAYS[0])
        report = analysis.report(rows)
        self.assertEqual(report["selection_differences"], 1)
        self.assertEqual(report["order_differences"], 0)
        self.assertEqual(report["by_effect"]["same"]["pending"], 1)
        rows[0]["recorded"] = book.moment(DAYS[1], 9).isoformat()
        rows[0]["order"] = rows[0]["alternatives"]["single"]["order"] = None
        self.assertEqual(analysis.report(rows)["days"][0]["effect"], "expired")

    def test_funding_can_change_choice_with_same_opinions(self):
        firms = choices()
        firms["S02"] = dict(firms["S01"], code="22220",
                            screen=dict(FIRM["screen"], limit=80, stop=79))
        self.assertEqual(analysis.choose(firms, ["S01", "S02"], book.balance(300000)), "S01")
        self.assertEqual(analysis.choose(firms, ["S01", "S02"], book.balance(9000)), "S02")
        self.assertIsNone(analysis.choose(firms, ["S01"], book.balance(9000)))

    def test_inconsistent_decision_and_terms_are_rejected(self):
        journal(self.home, [FIRST], [{"lead"}], firms=[choices(single="保留")])
        for field, value in (("limit", 999), ("capital", 10), ("code", "00000")):
            rows = book.history(self.home, DAYS[0])
            rows[0]["order"][field] = value
            with self.assertRaises(ValueError):
                analysis.report(rows)
        rows = book.history(self.home, DAYS[0])
        rows[0]["firms"]["S01"]["analysis"] = "候補"
        with self.assertRaises(ValueError):
            analysis.report(rows)
