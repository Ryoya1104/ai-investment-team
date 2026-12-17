from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_exit_review as view
import team_priority_exits as exits
import team_priority_view as page
from tests.test_team_priority_exits import comparison, FIRST
from tests.test_team_priority_view import sample


class ExitReviewTests(unittest.TestCase):
    def setUp(self):
        self.base, self.verified, self.prices = comparison()
        self.result = exits.simulate(self.base, self.verified, self.prices)
        self.checks = self.verified["daily"][FIRST]
        for k, c in self.checks.items():
            c["name"] = f"<{k}>"
        self.row = self.base["daily"][FIRST]

    def blocks(self):
        return view.blocks(FIRST, self.row, self.checks, self.result, self.prices)

    def test_summary_and_month(self):
        intro = view.overview(self.result, self.base)
        self.assertIn("-10,095円", intro)
        self.assertIn("同値だけなら見送り", intro)
        self.assertEqual(intro.count("<table"), 3)
        block = self.blocks()
        self.assertEqual(block.count('class="exit-check"'), 2)
        self.assertNotIn("<S01>", block)
        for value in ["&lt;S01&gt;", "上限 1,000円", "初期位置 950円", "追従幅 50円",
                      "追従・安値先", "2026-11-10", "1,000円（始値）", "-10,095円"]:
            self.assertIn(value, block)
        self.assertNotIn("同値だけなら見送り", block)
        self.assertEqual(view.small("108.50"), "108.5円")

    def test_bad_digest_or_other_basis(self):
        self.assertEqual(view.overview(None, self.base), "")
        with self.assertRaises(ValueError):
            view.overview(self.result, dict(self.base, date="2026-12-02"))
        self.result["date"] = "2026-12-15"
        with self.assertRaises(ValueError):
            view.overview(self.result, self.base)
        self.result.pop("checksum")
        self.result["checksum"] = digest(self.result)
        with self.assertRaises(ValueError):
            view.overview(self.result, self.base)

    def test_mismatched_market(self):
        self.checks["S01"]["code"] = self.checks["S02"]["code"]
        with self.assertRaises(ValueError):
            self.blocks()

    def test_lookup_on_touch_and_skipped(self):
        d = self.row["sessions"][0]
        item = self.prices[d]["10010"]
        self.prices[d]["10010"] = replace(item, o=1005, l=1000)
        self.assertIn("同値だけなら見送り", self.blocks())
        row = dict(state="skipped", label="S01", reason="touch")
        self.assertEqual(view.outcome(dict(state="complete", history={FIRST: row}), FIRST, "S01"),
                         ("配分なし", "—", "上限と同値まで"))
        with self.assertRaises(ValueError):
            view.outcome(dict(state="complete", history={FIRST: row}), FIRST, "S02")

    def test_no_selection_and_unresolved(self):
        self.row["groups"].update(single=[], lead=[])
        self.assertEqual(self.blocks(), "")
        account = dict(state="unresolved", stopped=FIRST, detail=dict(reason="split"))
        self.assertEqual(view.outcome(account, FIRST, "S01"), ("未確定", "—", "分割等"))
        self.assertEqual(view.amount(account), "未確定")

    def test_optional_view(self):
        data = sample()
        self.assertNotIn('id="exits"', page.render(*data))
        base, bundle, results, amounts = data
        bundle = (*bundle[:-1], self.prices)
        closing = dict(self.result, basis=digest(base))
        closing.pop("checksum")
        closing["checksum"] = digest(closing)
        with (TemporaryDirectory() as folder, patch.object(page.score, "evaluate", return_value=(base, bundle, results)),
              patch.object(page.money, "monthly", return_value=amounts), redirect_stdout(StringIO()),
              patch.object(page.simulations, "from_priority", return_value=(closing,)) as inspect):
            out = Path(folder)/"review.html"
            argv = ["--as-of", "2026-11-10", "--from-month", "2026-11-01", "--snapshot", "2026-11-12",
                    "--folder", folder, "--archive", folder, "--out", str(out), "--exit-review"]
            self.assertEqual(page.main(argv), 0)
            inspect.assert_called_once_with(base, bundle)
            doc = out.read_text(encoding="utf-8")
            self.assertIn('href="#exits"', doc)
            self.assertIn('id="exits"', doc)
            self.assertEqual(doc.count('class="exit-check"'), 2)
