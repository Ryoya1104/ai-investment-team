from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from paper_book import RULES
import session_accounts as accounts
from session_entry import metrics
from session_prices import lock
import session_stop_review as review
from session_switch import POLICY
from swing.forward import digest
from tests.test_session_accounts import fixture

GAP = [(99, 103, 97, 100), (100, 104, 98, 103), (88, 93, 82, 92)]


def example(prices=GAP):
    pool, quotes, answers = fixture(prices)
    days = pool["calendar"]
    for d in days:
        pool["periods"][d][0].update(published="2025-12-01", scheduled="2026-01-26")
    report = accounts.report(accounts.simulate("rule", pool, quotes, answers))
    return pool, quotes, dict(metrics(report), orders=report["orders"])


def archive(root, archive_sha="sample", final_order=True):
    pool, quotes, saved = example()
    days = pool["calendar"]
    if not final_order:
        pool["periods"][days[-1]] = []
        saved["orders"].pop()
        saved["submitted"] -= 1
    candidate = dict(screen=dict(status="passed"))
    prices = dict(prices=quotes, packets={d: dict(candidates={"33330": candidate}) for d in days})
    lock(root/"prices.json", prices)
    pool.update(prices=digest(prices), archive=archive_sha)
    lock(root/"pool.json", pool)
    study = dict(pool=digest(pool), rules=RULES, first=days[0], last=days[-1], sessions=len(days))
    lock(root/"all-sessions.json", study)
    for filename in ("entry-study", "entry-detail", "joint-market"):
        study = dict(source=digest(study))
        if filename == "joint-market":
            study["results"] = dict(full=dict(accounts=dict(value=saved)))
        lock(root/(filename + ".json"), study)
    lock(root/"switch.json", dict(source=digest(study), rules=RULES, policy=POLICY,
                                  first=days[0], last=days[-1],
                                  results=dict(full=dict(accounts=dict(value=saved, switch=saved)))))


class StopReviewTest(TestCase):
    def test_overnight_gap_uses_prior_trail_and_fee(self):
        pool, quotes, saved = example()
        before = deepcopy(saved)
        result = review.audit(pool, quotes, saved)
        trade, pending = result["orders"]
        self.assertEqual(trade["carried_stop"], 94)
        self.assertAlmostEqual(trade["at_stop_yen"], -609.7)
        self.assertAlmostEqual(trade["shortfall_yen"], 599.7)
        self.assertAlmostEqual(trade["pnl"], -1209.4)
        self.assertEqual(pending["outcome"], "pending")
        self.assertEqual(result["gaps"], 1)
        self.assertEqual(saved, before)

    def test_opening_loss_exceeds_original_budget(self):
        result = review.audit(*example(GAP[:2] + [(30, 35, 25, 31)]))
        self.assertEqual(result["over_budget"], 1)
        self.assertEqual(result["orders"][0]["risk_budget_yen"], 6000)
        self.assertIsNone(result["orders"][1]["over_budget"])

    def test_intraday_fill_excludes_earlier_high_and_skips_locked_day(self):
        pool, quotes, saved = example([GAP[0], (105, 120, 99, 102), (88, 88, 88, 88), (85, 92, 80, 90)])
        trade = review.audit(pool, quotes, saved)["orders"][0]
        self.assertEqual(trade["carried_stop"], 92)
        self.assertEqual(trade["locked_down"], [pool["calendar"][2]])
        self.assertAlmostEqual(trade["shortfall_yen"], 699.65)

    def test_same_day_stop_open_mark_and_unfilled_are_distinct(self):
        for bar, expected in [((100, 104, 85, 101), "closed"), (GAP[1], "open"),
                              ((112, 118, 101, 114), "unfilled"), ((88, 94, 82, 90), "gap_cancelled")]:
            report = review.audit(*example([GAP[0], bar]))
            self.assertEqual(report["orders"][0]["outcome"], expected)
            self.assertEqual(report["gaps"], 0)
            self.assertIsNone(report["orders"][0]["shortfall_yen"])

    def test_inconsistent_results_and_missing_prices_fail(self):
        for field in ("sell", "stop", "pnl"):
            pool, quotes, saved = example()
            saved["orders"][0][field] += 1
            with self.assertRaises(ValueError):
                review.audit(pool, quotes, saved)
        pool, quotes, saved = example()
        quotes[pool["calendar"][1]].clear()
        with self.assertRaises(ValueError):
            review.audit(pool, quotes, saved)

    def test_cli_only_reads_verified_chain(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive(root)
            before = {p: p.stat().st_mtime_ns for p in root.iterdir()}
            with patch("session_accounts.replay", side_effect=AssertionError), \
                    redirect_stdout(StringIO()) as output:
                review.main(["--out", tmp])
            result = json.loads(output.getvalue())
            self.assertEqual(result["value"], result["switch"])
            self.assertEqual({p: p.stat().st_mtime_ns for p in root.iterdir()}, before)
            (root/"entry-detail.json").unlink()
            lock(root/"entry-detail.json", dict(source="wrong"))
            with self.assertRaises(ValueError):
                review.run(root)
