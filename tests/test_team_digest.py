import unittest

import team_digest as brief


def dates():
    return {n: dict(status="not_due", last=day) for n, day in
            ((1, "2026-10-06"), (5, "2026-10-13"), (20, "2026-11-04"))}


def measured():
    chosen = dict(status="measured", pct=-2.0, members=["S01"])
    return dict(status="measured", benchmark_pct=0.07, last="2026-10-06",
                groups=dict(all=dict(pct=1.2), single_追跡=chosen, lead_追跡=chosen))


class SummaryTest(unittest.TestCase):
    def test_forced_and_discretionary_reviews_remain_distinct(self):
        cases = dict(S01=dict(gate="outside_budget"), S02=dict(gate="passed"))
        a = dict(リスク=dict(確認="要確認"), 単独=dict(評価="追跡"), 統括=dict(評価="追跡"))
        first = dict(rows=dict(S01=a, S02=a))
        choices = dict(評価=dict(values=["追跡", "判断保留", "追跡", "追跡"], varied_after=False, varied_before=True))
        visibility = dict(rows=dict(S02=choices))
        labels = dict(S01=dict(name="会社<1>"), S02=dict(name="会社&2"))
        concerns = dict(S01=dict(T5=dict(before=True, after=False)), S02=dict(F5=dict(before=True, after=True)))
        page = brief.block(cases, first, visibility, concerns, labels, dict(S02=dict(notes=["SigChgInC"])), dates())
        for term in ("今回の要点", "仮の予算外1社", "仮条件内でリスク担当が確認を求めたのは1社", "同じ2社",
                     "追跡・判断保留", "会社&lt;1&gt;", "会社&amp;2", "連結範囲", "上昇日の商い", "2026-10-13"):
            self.assertIn(term, page)
        self.assertNotIn("<1>", page)

    def test_dates_and_missing_data(self):
        dates_ = dates()
        self.assertIn("次は2026-10-06", brief.calendar(dates_))
        for kind, msg in (("partial", "価格不足"), ("awaiting_data", "日足待ち")):
            dates_[1]["status"] = kind
            text = brief.calendar(dates_)
            self.assertIn(msg, text)
            self.assertIn("次は2026-10-13", text)
            self.assertNotIn("0.00%", text)
        dates_[1] = current = measured()
        text = brief.calendar(dates_)
        for term in ("+1.20%", "+0.07%", "選択の差は測れません"):
            self.assertIn(term, text)
        current["groups"]["lead_追跡"] = dict(members=["S02"], pct=-0.52, status="measured")
        self.assertIn("単独-2.00%、統括-0.52%", brief.calendar(dates_))
        current["groups"]["lead_追跡"] = dict(members=[], status="no_selection")
        self.assertNotIn("統括-0.52%", brief.calendar(dates_))

    def test_changes_when_counts_are_equal(self):
        a = dict(単独=dict(評価="追跡"), 統括=dict(評価="判断保留"))
        b = dict(単独=a["統括"], 統括=a["単独"])
        labels = dict(S01=dict(name="例A"), S02=dict(name="例B"))
        text = brief.comparison(dict(rows=dict(S01=a, S02=b)), None, labels)
        self.assertIn("内訳が異なります", text)
        self.assertIn('加わった会社は<a href="#S02">', text)
        self.assertIn('外れた会社は<a href="#S01">', text)
        self.assertEqual(brief.calendar(None), "")
