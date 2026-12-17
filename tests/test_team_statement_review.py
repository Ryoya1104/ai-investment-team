from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_statement_review as review
from tests.test_team_partial_finance import details
from tests.test_team_statement_dialogue import records, reply
from tests.test_team_statement_watch import data, watch, DAY
from tests.test_team_prices import bar


def result():
    sample = review.debate.target(*records())[0]
    return review.debate.examine(sample, lambda role, job: reply(job))


class StatementReviewTests(unittest.TestCase):
    def test_claim_and_exchange(self):
        row = result()
        text = review.conversation(row, "S01")
        self.assertEqual(text.count("<table"), 2)
        for phrase in ("強弱が混在", "各条件で安定し相違", "選択肢を逆順", "補足あり", "営業損益の推移", "比較の不足"):
            self.assertIn(phrase, text)
        row["rows"]["S01"]["仮説全体"]["varied"] = True
        self.assertIn("揺れあり", review.conversation(row, "S01"))
        row["rounds"]["added"]["first"]["S01"]["次の確認"] = "<tag>"
        self.assertNotIn("<tag>", review.conversation(row, "S01"))

    def test_financial_and_reference_data(self):
        entry = details(dict(OP="-100", ChgByASRev="true"), dict(OP="-10", SigChgInC="true"))
        text = review.information(entry)
        for phrase in ["営業赤字が縮小", "連結範囲", "会計方針", "当期の注記", "前年同期の注記", "公表"]:
            self.assertIn(phrase, text)
        self.assertIn("比較不可", review.information(dict(state="held", reason="basis_changed")))
        event = dict(status="partial", details=entry, corrected_before=True, changed_basis=True)
        self.assertIn("同じ期末の発表", review.actual(event))
        self.assertIn("履歴が空", review.publication(dict(history="empty", first=None)))
        self.assertIn("業績予想修正", review.publication(
            dict(first="2026-02-05T15:31:00+09:00", categories=["guidance"], amount=1)))

    def test_horizon_and_comparison(self):
        args = data()
        dates = args[1]["calendar"]
        item = watch.audit(*args)["daily"][DAY]["S01"]
        for d in dates:
            ticker = review.moves.light_day.BENCHMARK_CODE
            args[2][d][ticker] = bar(d, ticker, 100, 100)
        text = review.subsequent(item, dates, args[2], DAY)
        for phrase in ("一度割り込み回復", "見直し条件に到達", "根拠を維持", "0.00%", "20営業日",
                       "次の実績", "対象開示なし", "候補日前日の25日線"):
            self.assertIn(phrase, text)
        item["horizons"]["20"] = dict(status="not_due")
        self.assertIn("期間未到来", review.subsequent(item, dates, args[2], DAY))
        item["horizons"]["5"]["last"] = dates[-1]
        with self.assertRaises(ValueError):
            review.subsequent(item, dates, args[2], DAY)

    def test_validation_and_overview(self):
        entry = dict(k=1)
        review.complete(dict(entry, checksum=digest(entry)))
        with self.assertRaises(ValueError):
            review.complete(dict(k=2, checksum=digest(entry)))
        text = review.intro(dict(companies=1), {k: dict(moved=1) for k in review.FIELDS},
                            dict(partial=1), watch.summary(watch.audit(*data())))
        self.assertIn("3回ずつで違う見方", text)
        self.assertIn("1社", text)

    def test_new_file(self):
        with (TemporaryDirectory() as tmp, redirect_stdout(StringIO()), redirect_stderr(StringIO()),
              patch.object(review, "generate", return_value="確認")):
            path = Path(tmp)/"statement.html"
            argv = ["--as-of", DAY, "--from-month", "2026-02-01", "--snapshot", "2026-11-12",
                    "--folder", tmp, "--archive", tmp, "--out", str(path)]
            self.assertEqual(review.main(argv), 0)
            with self.assertRaises(SystemExit):
                review.main(argv)
            self.assertEqual(path.read_text(encoding="utf-8"), "確認")
