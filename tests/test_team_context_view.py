from copy import deepcopy
import unittest

import team_context_view as page
from tests.test_team_reply_questions import run


def values():
    return dict(day="2026-01-05", short=99.68, long=102.92, old=99.32, slope="0.36",
                previous=101, close=114, move=1, substitute=99.16, revised="-0.16", would_lose=True,
                window=dict(up=9, other=11, mean_up=200, mean_other=250, ratio="0.80"), flat=2,
                today=500, prior_mean=200, relative="2.50", other19=dict(ratio="0.65"))


class ContextViewTests(unittest.TestCase):
    def test_fixed_window_day_and_counterfactual(self):
        _, subjects, before = run()
        subject, facts = subjects["S01"], values()
        subject["当日についての補足"] = page.extra.notes(subject, facts)
        after = deepcopy(before)
        after["rounds"]["repeat"]["peer"]["S01"]["見方"] = "揺れ"
        counts = page.extra.inspect(["S01"], before, after)
        text = page.section("S01", subject, facts, before, after, counts["S01"])
        for word in ("仮に当日の終値", "99.16円", "99.32円", "-0.16%", "+0.36%", "同文または逆順で揺れ",
                     "補足後に交換した答え", "仮定（実績とは別）"):
            self.assertIn(word, text)
        self.assertNotIn("上昇日の平均出来高", text)
        facts.update(revised="0.15")
        with self.assertRaises(ValueError):
            page.section("S01", subject, facts, before, after, counts["S01"])

    def test_different_windows_and_no_comparison(self):
        subject = dict(主張={"B1": ""}, 指摘={"T5": ""}, 反論候補={"B2": ""})
        data = values()
        data.update(move=-1, close=98, other19=dict(ratio=None))
        text = page.measurements(subject, data)
        for word in ("前日までの20日", "当日までの20日", "残り19日", "下落・変わらず11日",
                     "うち変わらず2日", "2.50倍", "0.80倍", "比較不可", "当日は上昇日の集計には入りません"):
            self.assertIn(word, text)
        self.assertNotIn("25日線", text)
        self.assertNotIn("実績とは別", text)
