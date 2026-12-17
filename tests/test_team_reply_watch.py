from dataclasses import replace
import unittest

import team_reply_watch as watch
from tests.test_team_deliberation_live_view import fixture
from tests.test_team_hypotheses import history


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.bundle, self.cases = fixture()
        self.data, self.reg, _, self.result, _ = self.bundle
        bars = history([100]*99 + [110, 132])
        bars[99] = replace(bars[99], h=130, l=100)
        bars[100] = replace(bars[100], h=150, l=131)
        self.reg["date"] = bars[99].date
        self.reg["scheduled"][0] = bars[100].date
        self.data["horizons"]["1"]["last"] = bars[100].date
        self.bars = bars
        self.markets = {}
        self.reply = self.result["rounds"]["response"]["S01_B3"]

    def test_two_signs_and_date(self):
        self.reply["応答"] = "限定的・B1"
        feed = watch.collect(self.markets)
        feed(self.reg, 1, {"12340": self.bars, "99990": []})
        self.assertEqual(set(self.markets[1][1]), {"12340"})
        html = watch.timeline(self.bundle, self.cases, self.markets)
        for label in ("弱点と支えが両方残る", "当初の高値との比較　上回る", "日足の未受信",
                      "期間未到来", "テスト&lt;社名&gt;"):
            self.assertIn(label, html)
        with self.assertRaises(ValueError):
            feed(self.reg, 1, {})
        self.reg["date"] = "2023-12-31"
        with self.assertRaises(ValueError):
            watch.timeline(self.bundle, self.cases, self.markets)

    def test_unavailable_and_no_claim(self):
        self.assertIn("ありません", watch.timeline(self.bundle, self.cases, {}))
        self.reply["応答"] = "限定的・B1"
        watch.collect(self.markets)(self.reg, 1, {})
        with self.assertRaises(ValueError):
            watch.timeline(self.bundle, self.cases, self.markets)
        self.data["horizons"]["1"]["companies"]["S01"] = None
        self.assertIn("日足不足", watch.timeline(self.bundle, self.cases, self.markets))
        self.assertIn("開示", watch.state("F2", "F4", dict(status="filing")))
        self.reply["応答"] = "限定的・T1"
        with self.assertRaises(ValueError):
            watch.timeline(self.bundle, self.cases, self.markets)

    def test_no_topics(self):
        bundle, cases = fixture(topics=False)
        self.assertIn("ありません", watch.timeline(bundle, cases, {}))
