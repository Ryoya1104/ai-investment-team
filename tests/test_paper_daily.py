from copy import deepcopy
from datetime import timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from paper_book import balance, commit, history, moment, proposal, settle, RULES
import paper_daily as daily
from paper_view import render
from tests.test_paper import bars

DAY = "2026-01-05"
AT = moment(DAY, 21)
TOMORROW = "2026-01-06"
FIRST = (99, 103, 97, 100)
FIRM = dict(name="試験<株>", code="33330", screen=dict(status="passed", limit=100, stop=90,
            width=10, shares=100), claim="T1", risk="追跡可", assessment="追跡", schedule="予定未確認")


def previous():
    a = balance(RULES["capital"])
    return dict(next=TOMORROW, account=a, order=proposal(DAY, a, FIRM, bars([FIRST])[0]))


class BookTest(unittest.TestCase):
    def test_capacity_risk_and_fees(self):
        self.assertTrue(previous()["order"])
        for firm in [dict(FIRM, risk="要確認"), dict(FIRM, assessment="慎重"), dict(FIRM, claim="留保"),
                     dict(FIRM, screen=dict(status="no_slot"))]:
            self.assertIsNone(proposal(DAY, balance(300000), firm, bars([FIRST])[0]))
        for wallet in (balance(10000), balance(50000), balance(300000, active={"code": "x"})):
            self.assertIsNone(proposal(DAY, wallet, FIRM, bars([FIRST])[0]))

    def test_unfilled_no_reuse_and_gap(self):
        for bar in [(110, 115, 101, 109), (88, 112, 70, 106), (120, 120, 120, 120)]:
            record = settle(previous(), TOMORROW, bars([FIRST, bar]))
            self.assertIsNone(record["active"])
            self.assertEqual(record["equity"], 300000)
            self.assertNotIn("buy", record)
        record = settle(previous(), TOMORROW, bars([FIRST, (101, 105, 89, 93)]))
        self.assertEqual((record["buy"], record["sell"]), (100, 90))
        self.assertAlmostEqual(record["pnl"], -1009.5)
        self.assertAlmostEqual(record["cash"], 298990.5)

    def test_trail_and_later_open_gap(self):
        series = bars([FIRST, (98, 106, 97, 104), (80, 88, 79, 84)])
        a = settle(previous(), TOMORROW, series)
        self.assertEqual(a['buy'], 98)
        self.assertAlmostEqual(a['equity'], 300595.1)
        before = dict(account=a, order=None, next=series[-1].date)
        closing = settle(before, before["next"], series)
        self.assertEqual(closing["sell"], 80)
        self.assertAlmostEqual(closing["equity"], 298191.1)
        self.assertIsNone(closing["active"])

    def test_maximum_hold_and_no_sale_when_locked(self):
        series = bars([FIRST]+[(100, 104, 99, 102)]*4+[(95, 95, 95, 95), (96, 98, 88, 90)])
        state = previous()
        for bar in series[1:]:
            a = settle(state, bar.date, series)
            state = dict(account=a, order=None, next="2026-01-"+str(int(bar.date[-2:])+1).zfill(2))
            if bar is series[4]:
                normal = bars([FIRST]+[(100, 104, 99, 102)]*5)
                end = settle(state, state["next"], normal)
                self.assertEqual(end["sell"], 102)
            if bar is series[5]:
                self.assertTrue(a["active"])
        self.assertEqual(a["sell"], 94)

    def test_data_gap_split_and_amendment(self):
        current = (100, 104, 98, 103)
        for series in [[], bars([FIRST]), bars([FIRST, current], {1: .5}),
                       bars([(99, 103, 92, 98), current])]:
            with self.assertRaises(ValueError):
                settle(previous(), TOMORROW, series)
        with self.assertRaises(ValueError):
            settle(previous(), "2026-01-07", bars([FIRST, current]))

    def test_immutable_journal_and_deadline(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            order = previous()["order"]
            a = balance(300000)
            with self.assertRaises(ValueError):
                commit(home, None, DAY, TOMORROW, a, moment(TOMORROW, 9), "遅延", order=order)
            commit(home, None, DAY, TOMORROW, a, AT, "模擬", order=order)
            with self.assertRaises(ValueError):
                commit(home, None, DAY, TOMORROW, a, AT, "変更")
            ledger = history(home, DAY)
            self.assertEqual(ledger[0]["order"], order)
            body = render(ledger, "照合", None, AT)
            self.assertIn("試験&lt;株&gt;", body)
            self.assertNotIn("<script", body)
            p = home/"journal"/(DAY+".json")
            p.write_text(p.read_text(encoding="utf-8").replace("300000", "310000"), encoding="utf-8")
            with self.assertRaises(ValueError):
                history(home, DAY)

class DailyTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.market = {"33330": bars([FIRST])}
        self.now = AT
        self.label = "S01"
        self.item = dict(name="試験会社", schedule="予定未確認", research=dict(screen=deepcopy(FIRM["screen"])))
        self.source = dict(version=4, date=DAY, budget=dict(capital=300000, risk_pct=2, positions=1,
                                                           earnings_days=3),
                           report=dict(cutoff=moment(DAY, 20, 16).isoformat(), stopped=True,
                                       rows={"S01": self.item}))
        self.run = dict(events=[dict(date=DAY, kind="links", status="checked",
                                     reviewed=self.source["report"]["cutoff"])])
        self.link("light_review.history", (self.run, [{"day": DAY}]))
        self.link("light_study.inputs", ({}, {}, "sha"))
        self.link("light_study.market", (self.market, {}))
        self.link("light_study.read_saved", dict(labels={"S01": "33330"}))
        self.link("next_session", TOMORROW)
        self.item["research"].update(signals={"T1": 1}, missing={
            k: "insufficient" for k in ("fundamental", "breakout", "news", "rebound")})
        self.source.update(labels={"S01": "33330"}, selection={"items": [{"code": "33330", "label": "S01"}]})
        self.freeze = self.link("selection.freeze", self.source)
        self.call = self.link("analyze", None)
        self.result = dict(comparison=dict(complete=True, lead="S01", rows={"S01": {
            "分析": {"評価": "候補", "根拠": "T1"}, "統括": {"評価": "候補", "根拠": "T1"},
            "反証": {"評価": "該当なし", "根拠": "留保"}}}))

    def link(self, name, result):
        p = patch("paper_daily."+name, return_value=result)
        self.addCleanup(p.stop)
        return p.start()

    def process(self):
        return daily.process(self.home, self.home, DAY, now=lambda: self.now)

    def test_replay_weekend_and_one_registration(self):
        self.call.return_value = self.result
        rows, _, _ = self.process()
        self.assertTrue(rows[0]["order"])
        self.assertTrue(rows[0]["alternatives"]["rule"]["order"])
        self.assertTrue(rows[0]["alternatives"]["single"]["order"])
        self.assertTrue(rows[0]["stopped"])
        rendered = render(rows, "待機", None, self.now)
        self.assertIn("終値が25日線を上回る", rendered)
        self.assertIn("通常の候補提示は停止", rendered)
        self.assertNotIn("<script", rendered)
        self.assertEqual(self.process()[0], rows)
        self.call.assert_called_once()
        self.now = moment(TOMORROW, 18)
        self.assertIn("未着", self.process()[1])
        self.call.assert_called_once()

    def test_before_review_or_missing_receipt(self):
        self.now = moment(DAY, 17, 10)
        self.assertFalse(self.process()[0])
        self.now = AT
        self.run["events"][0]["status"] = "partial"
        self.assertFalse(self.process()[0])
        self.run["events"][0]["status"] = "checked"
        self.freeze.side_effect = ValueError("日別取得未完了")
        with self.assertRaises(ValueError):
            self.process()
        self.call.assert_not_called()

    def test_no_screened_company_means_zero_calls(self):
        self.source["report"]["rows"] = {}
        self.source["labels"] = {}
        self.source["selection"]["items"] = []
        row = self.process()[0][0]
        self.assertEqual(row["calls"], 0)
        self.assertIsNone(row["order"])
        self.call.assert_not_called()

    def test_failed_response_never_retried(self):
        skipped = self.process()[0][0]
        self.assertIsNone(skipped["order"])
        self.assertIsNone(skipped["alternatives"]["single"]["order"])
        self.assertTrue(skipped["alternatives"]["rule"]["order"])
        self.call.return_value = self.result
        self.assertIsNone(self.process()[0][0]["order"])
        self.call.assert_called_once()

    def test_no_retroactive_order_and_crossing_the_deadline(self):
        self.now = moment(TOMORROW, 9)
        self.assertIsNone(self.process()[0][0]["order"])
        self.call.assert_not_called()

    def test_material_changes_are_rejected(self):
        self.source["labels"]["S01"] = "40400"
        with self.assertRaises(ValueError):
            self.process()
        self.call.assert_not_called()

    def test_no_budget_changes(self):
        self.source["budget"]["capital"] *= 2
        with self.assertRaises(ValueError):
            self.process()
        self.call.assert_not_called()

    def test_late_answer_held(self):
        def answer(*_):
            self.now = moment(TOMORROW, 9)
            return self.result
        self.call.side_effect = answer
        self.assertIsNone(self.process()[0][0]["order"])
        self.call.assert_called_once()

    def test_no_new_orders_while_holding(self):
        active = dict(previous()["order"], dates=["2026-01-04"])
        prior = dict(order=None, next=DAY, account=balance(290000, active=active), checksum="prior",
                     recorded=(AT-timedelta(days=1)).isoformat())
        self.link("history", [prior])
        self.link("settle", prior["account"])
        row = self.process()[0][-1]
        self.assertEqual(row["reason"], "保有枠使用中")
        self.assertIsNone(row["order"])
        self.call.assert_not_called()

    def test_lock_excludes_overlapping_processes(self):
        with daily.exclusive(self.home):
            with self.assertRaises(OSError):
                with daily.exclusive(self.home):
                    self.fail("overlapping execution")
        with daily.exclusive(self.home):
            self.assertTrue((self.home/"paper.lock").is_file())

    def test_single_call_missing_day_and_late_catchup(self):
        self.call.return_value = self.result
        first = self.process()[0][0]
        self.assertIsNotNone(first["order"])
        later = "2026-01-07"
        self.now = moment(later, 17, 10)
        self.market["33330"] = bars([FIRST, (100, 104, 98, 103), (88, 93, 82, 92)])
        self.link("light_review.history", (self.run, [{"day": later}]))
        self.link("next_session", later)
        ledger, message, pending = self.process()
        self.assertEqual(len(ledger), 2)
        self.assertTrue(ledger[-1]["account"]["active"])
        self.assertEqual(ledger[-1]["calls"], 0)
        self.assertIn("期限超過", ledger[-1]["reason"])
        self.assertIn("夜間", message)
        self.assertEqual(pending[1]["sell"], 88)
        self.assertIn("1敗", render(ledger, message, pending, self.now))
        self.assertEqual(self.process()[0], ledger)
        self.call.assert_called_once()

    def test_no_second_run_on_closed_dates(self):
        fri = "2026-01-09"
        mon = "2026-01-13"
        self.link("light_review.history", (self.run, [{"day": fri}]))
        commit(self.home, None, fri, mon, balance(300000), moment(fri, 21), "見送り")
        result = daily.process(self.home, self.home, fri, now=lambda: moment("2026-01-11", 21))
        self.assertEqual(len(result[0]), 1)
        self.assertIn("待っています", result[1])
        self.call.assert_not_called()
