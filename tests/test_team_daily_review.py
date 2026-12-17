import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from swing.forward import digest
import team_daily_review as page
from tests.test_team_deliberation_live_view import fixture
from tests.test_team_prices import bar


def study(missing=False, topics=True):
    value = None if missing else (105/100-1)*100
    bundle, cases = fixture(topics=topics, price=value)
    data, reg, _, _, raw = bundle
    experts = {role: {"見方": "判断保留", "根拠": key}
               for role, key in (("trend", "T1"), ("breakout", "B1"), ("rebound", "R1"))}
    row = {"単独": {"評価": "追跡"}, "統括": {"評価": "追跡", "根拠": "T1"},
           "強気": "留保", "リスク": {"確認": "要確認", "注目": "仮条件"},
           "弱気": None, "再応答": None, "専門": experts}
    first = dict(comparison=dict(rows={"S01": row}, single="留保", lead="留保"))
    base = reg["initial"]
    base.update(plan=digest({}), source=digest(raw), trial=digest(first), budget=dict(capital=12345))
    base["rows"]["S01"]["claim"] = "留保"
    facts = {"S01": dict(ticker="1234", notes=[])}
    market = [bar(reg["date"], "12340", 90, 90), bar(reg["scheduled"][0], "12340", 100, 105)]
    prices = {1: (digest(reg), {"12340": None if missing else market})}
    return bundle, raw, {}, cases, first, facts, cases, prices


class ReviewTests(unittest.TestCase):
    def test_shows_frozen_and_follow_up(self):
        page1 = page.render(*study())
        for text in ("チームの優先候補はありません", "締め切り後の補足", "テスト&lt;社名&gt;", "12,345円",
                     "決算予定未確認", "資料保留", "応答を読むと", "+5.00%", "+2.00pt", "主張なし",
                     "日足の未受信", "期間未到来"):
            self.assertIn(text, page1)
        self.assertNotIn("<社名>", page1)
        self.assertNotIn("<script", page1)

    def test_absent_and_missing(self):
        page1 = page.render(*study(True, False))
        self.assertIn("追加の論点なし", page1)
        self.assertIn("一部の価格不足", page1)
        self.assertIn("価格不足", page1)
        self.assertNotIn("全て見送り", page1)
        self.assertNotIn("応答を読むと", page1)

    def test_stop_wrong_day_price_or_original(self):
        for kind in ("day", "price", "trial", "identity", "future", "mismatch"):
            args = study()
            bundle, raw, _, cases, first, facts, later, prices = args
            if kind == "day":
                bundle[0]["date"] = "2024-04-02"
            if kind == "price":
                prices[1][1]["12340"][-1] = bar(bundle[1]["scheduled"][0], "12340", 100, 101)
            if kind == "trial":
                first["comparison"]["single"] = "S01"
            if kind == "identity":
                facts["S01"]["ticker"] = "2345"
            if kind == "future":
                prices[20] = prices[1]
            if kind == "mismatch":
                prices[1] = "stale", prices[1][1]
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                page.render(*args)

    def test_reasons_cannot_hide_divergence(self):
        answers = {order: {"exchange": {role: {"id": {"継続の評価": "判定困難", "継続の確認": "保留"}}
                                        for role in page.reasons.base.ACTORS}} for order in page.reasons.base.ORDERS}
        render = lambda: page.interpretations(dict(rounds=answers), "id", "継続")
        self.assertIn("両役・両順で一致", render())
        answers["reverse"]["exchange"]["peer"]["id"]["継続の確認"] = "両方を再観測"
        self.assertIn("弱気・逆順", render())
        self.assertIn("両方を再観測", render())
        self.assertNotIn("両役・両順で一致", render())

    def test_no_overwrite_or_registration_with_revision(self):
        with TemporaryDirectory() as tmp, patch.object(page, "private_folder"), \
                patch.object(page, "build", return_value="本文") as build:
            path = Path(tmp)/"actual.html"
            args = ["--folder", tmp, "--input", "a", "--revised", "b", "--out", str(path)]
            with self.assertRaises(SystemExit):
                page.main(args)
            self.assertFalse(path.exists())
            self.assertEqual(page.main(args+["--supplement", "--reasons"]), 0)
            self.assertTrue(build.call_args.args[0].reasons)
            self.assertEqual(path.read_text(encoding="utf-8"), "本文")
            with self.assertRaises(SystemExit):
                page.main(args+["--supplement"])
