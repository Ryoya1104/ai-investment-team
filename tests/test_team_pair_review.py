from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_pair_review as review
import team_statement_review as page
from tests.test_team_statement_pairs import fixture, DAY, runner


class PairReviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.batch = fixture(self.root)
        self.data = self.batch[1][DAY][1]
        self.records, n = review.pairs.conduct(self.batch, 6, runner)
        self.assertEqual(n, 6)
        self.case = self.records[DAY]["rows"]["S01"]
        self.origin = {k: self.data["tests"][k]["S01"] for k in ("reply", "after")}
        self.companies = {DAY: {"S01": {"name": "<対象>"}}}

    def test_read_only_and_sections(self):
        with patch.object(review.pairs, "restore", return_value=self.batch):
            replay = review.load(None, None, None)
            self.assertEqual(replay, (self.batch, self.records))
            top, cards = review.sections(replay, (None, None), None, self.companies)
        self.assertEqual(set(cards), {(DAY, "S01")})
        self.assertIn(f'#{review.anchor(DAY)}-S01', top)
        self.assertIn("&lt;対象&gt;", top)
        self.assertIn("延べ1社", top)
        self.assertNotIn("<対象>", top)
        self.assertEqual(top.count("<table"), 1)
        text = cards[DAY, "S01"]
        for phrase in ("各条件で安定し相違", "以前の応答", "後から選び直した", "当期も営業赤字",
                       self.origin["reply"]["応答"], self.case["explanation"], "判断保留"):
            self.assertIn(phrase, text)
        for obs in self.case["fields"].values():
            self.assertIn(" ／ ".join(obs["blind"]), text)
            self.assertIn(" ／ ".join(obs["shown"]), text)

    def test_omitted_and_uncertain(self):
        self.assertEqual(review.sections(None, (), None, None), ("", {}))
        self.assertEqual(review.card(dict(self.case, trigger=None), None), "")
        changing = self.case["fields"]["仮説全体"]
        choices = changing["shown"].copy()
        choices[-1] = changing["blind"][0]
        self.case["fields"]["仮説全体"] = review.pairs.repeat.compare(changing["blind"], choices)
        for term in (review.pairs.HOLD, review.pairs.UNRESOLVED):
            text = review.card(dict(self.case, explanation=term, trigger="<危険>"), self.origin)
            self.assertIn(term, text)
            self.assertIn("揺れあり", text)
            self.assertIn("&lt;危険&gt;", text)

    def test_mismatch(self):
        with patch.object(review.pairs, "restore", return_value=None), self.assertRaises(ValueError):
            review.sections((self.batch, self.records), (None, None), None, self.companies)
        with self.assertRaises(ValueError):
            review.card(dict(self.case, explanation="一つだけ"), self.origin)
        altered = deepcopy(self.case)
        altered["fields"]["仮説全体"]["consistent_change"] = False
        with self.assertRaises(ValueError):
            review.card(altered, self.origin)
        self.origin["after"]["業績面"] = "ほかの回答"
        with self.assertRaises(ValueError):
            review.card(self.case, self.origin)
        self.case["explanation"] = review.pairs.HOLD
        with patch.object(review.pairs, "restore", return_value=self.batch), self.assertRaises(ValueError):
            review.sections((self.batch, self.records), (None, None), None, self.companies)

    def test_pairs_are_optional(self):
        argv = ["--as-of", DAY, "--from-month", "2026-02-01", "--snapshot", "2026-11-12",
                "--folder", str(self.root), "--archive", str(self.root)]
        with patch.object(page, "generate", return_value="確認") as build, redirect_stdout(StringIO()):
            for flag in (False, True):
                path = self.root/(str(flag)+".html")
                self.assertEqual(page.main(argv+["--out", str(path)]+(["--pairs"] if flag else [])), 0)
                self.assertEqual(build.call_args.args[0].pairs, flag)
