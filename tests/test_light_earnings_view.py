import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import light_earnings_view as view
import light_fins
import light_review
import light_schedule
from swing.forward import digest
from swing.record_store import save_once
from tests.test_light_history import DAY, CODE, START, filing
from tests.test_light_results import prior


def events(day=DAY):
    info = dict(candidates=1, selected=1, tasks=0, created=START.isoformat())
    return [dict(kind="prices", date=day, status="history_shortfall"),
            dict(kind="roster", date=day, status="checked", study=info)]


class EarningsViewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.api = Mock(calls=0)
        self.at = START + timedelta(hours=2)
        self.clock = lambda: self.at
        (self.root / "start-date.txt").write_text(DAY, encoding="ascii")
        audit = dict(expected=40, usable=33, excluded=7, overlap=1,
                     no_trade=["A", "B"], outside_roster=list("CDEFGH"))
        inputs = patch("light_study.inputs", return_value=(audit, None, "audit"))
        inputs.start()
        self.addCleanup(inputs.stop)
        item = dict(name="架空会社<script>", code=CODE, selected=True, viewpoints=["trend"])
        study = dict(date=DAY, created=START.isoformat(), candidates=[item], tasks=[], cap=5,
                     labels={"S01": CODE}, stage="comparison_only", audit_sha256="audit")
        save_once(self.root / "study", DAY, dict(study, checksum=digest(study)), indent=2)

    def job(self):
        with patch("light_schedule.run", return_value=events()):
            return light_schedule.job(self.root, factory=lambda: self.api, clock=self.clock)

    def test_frozen_data_and_price_only_when_history_is_unverifiable(self):
        self.api._get.return_value = [filing(Code="30000", DiscDate=DAY)]
        light_fins.capture(self.api, self.root, DAY, clock=self.clock)
        plan = dict(Code=CODE, PubDate="2026-03-01", SchDate="2026-04-30", FQName="FY", FYE="0331")
        self.api._get.side_effect = [[filing(SigChgInC="true", DiscNo="<tag>"), prior()], [plan]]
        run = self.job()
        event = run["events"][-1]
        self.assertEqual((event["status"], event["linked"], event["matched"]), ("checked", 1, 1))
        self.assertEqual(run["status"], "history_shortfall")
        self.assertEqual(event["packet"]["counts"]["fundamental"], 1)
        self.assertEqual(event["disclosures"]["hits"], 0)
        self.assertIn("候補の決算関連開示　0社 0件", light_review.body(self.root))
        self.at += timedelta(seconds=1)
        self.job()
        self.assertEqual(self.api._get.call_count, 3)
        with patch("urllib.request.urlopen") as network:
            path = light_review.publish(self.root)
            text = path.read_text(encoding="utf8")
            for term in ("候補に該当するのは0社", "連結範囲の重要な変更", "黒字転換", "前年同期比 +66.67%",
                         "比較資料 1件", "業績担当の保留 0件", "対象と数値が一致", "2026-04-30",
                         "公表 2026-02-02", "開示番号 &lt;tag&gt;", "架空会社&lt;script&gt;"):
                self.assertIn(term, text)
            self.assertNotIn("<script>", text)
            self.assertIn(f'href="#filing-{CODE}"', text)
            self.assertEqual(text.count(f'id="filing-{CODE}"'), 1)
            self.assertIn('href="#candidates"', text)
            saved = next((self.root / "reports").glob("*.html"))
            self.assertIn(saved.name, text)
            self.assertIn("保存版　夕方", saved.read_text(encoding="utf8"))
            original = saved.read_bytes()
            max((self.root / "packets").rglob("*.json")).write_bytes(b"{}")
            text = light_review.publish(self.root).read_text(encoding="utf8")
            self.assertIn("比較は保留", text)
            self.assertIn("黒字転換", text)
            next((self.root / "fins-history").rglob("*.json")).write_bytes(b"{}")
            text = light_review.publish(self.root).read_text(encoding="utf8")
            self.assertIn("決算の表示を保留", text)
            self.assertNotIn('href="#filing-', text)
            self.assertEqual(saved.read_bytes(), original)
            self.assertIn("架空会社", text)
            self.assertNotIn("黒字転換", text)
            network.assert_not_called()

    def test_network_error_retry_and_overnight_delay(self):
        self.api._get.side_effect = [OSError("private-detail"), [], [filing(Sales="")], []]
        failed = self.job()
        self.assertEqual(failed["status"], "error")
        self.assertNotIn("private-detail", str(failed))
        self.assertIn("履歴を取得できません", light_review.body(self.root))
        self.at += timedelta(minutes=15)
        recovered = self.job()
        self.assertEqual(recovered["events"][-1]["linked"], 1)
        text = light_review.body(self.root)
        self.assertIn("当日開示は未確認", text)
        self.assertIn("前年比は保留", text)
        self.assertIn("データなし", text)
        self.at += timedelta(hours=6)
        result = self.job()
        self.assertEqual(result["events"][-1]["status"], "partial")
        self.assertIn("履歴が空", light_review.body(self.root))
        self.assertNotIn("公表 2026-02-02", light_review.body(self.root))

    def test_latest_date_only_and_skip_when_unchecked_or_out_of_time(self):
        rows = events() + events("2026-03-13")
        self.api._get.side_effect = [[filing()], []]
        light_schedule.earnings(self.api, self.root, rows, self.clock, time.monotonic())
        self.api._get.assert_any_call("/fins/summary", {"code": CODE})
        self.api._get.assert_any_call("/fins/earnings-date", {"code": CODE})
        self.assertEqual((rows[-1]["date"], rows[-1]["linked"]), (DAY, 1))
        rows = [dict(kind="prices", date=DAY, status="error")] + events("2026-03-13")
        light_schedule.earnings(self.api, self.root, rows, self.clock, time.monotonic())
        self.assertEqual(len(rows), 3)
        self.at += timedelta(hours=6)
        rows = events()
        light_schedule.earnings(self.api, self.root, rows, self.clock, time.monotonic() - 3001)
        self.assertEqual(rows[-1]["status"], "error")
        self.assertEqual(self.api._get.call_count, 2)

    def test_amount_units(self):
        self.assertEqual(view.amount(100000000), "1.00億円")
        self.assertEqual(view.amount(-12000), "-1.20万円")
        self.assertEqual(view.amount(0), "0円")
        self.assertEqual(view.amount(None), "データなし")
