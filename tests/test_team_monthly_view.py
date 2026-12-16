from html.parser import HTMLParser
from unittest.mock import patch
import unittest

import team_monthly_quality as quality
import team_monthly_score as scores
import team_monthly_view as view
from tests.test_team_monthly_quality import sample
from tests.test_team_history_score import dataset


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements, self.ids, self.links = set(), [], []
        self.src = []

    def handle_starttag(self, tag, attrs):
        self.elements.add(tag)
        values = dict(attrs)
        if "id" in values:
            self.ids.append(values["id"])
        if "href" in values:
            self.links.append(values["href"])
        if "src" in values:
            self.src.append(values["src"])


class MonthViewTest(unittest.TestCase):
    def setUp(self):
        self.source, self.records = sample()
        self.market = dataset()[-1]
        cal = self.source["calendar"]
        self.source["calendar"] = cal[:cal.index(max(self.records))+6]
        self.source["date"] = self.source["calendar"][-1]
        for d, packet in self.source["packets"].items():
            packet.update(start=cal[0], continuous=100, candidates=len(packet["rows"]))
            for row in packet["rows"].values():
                row["name"] = "<script>company & name</script>"
            self.records[d].update(logs=[], reused=[])

    def render(self):
        data = scores.summarize(self.source, self.records, self.market)
        audit = quality.audit(self.source, self.records)
        with patch("subprocess.run", side_effect=AssertionError):
            return view.render(self.source, self.records, data, audit)

    def test_no_followers_held_no_candidates_and_links(self):
        raw = self.render()
        self.assertIn("比較できる月はありません", raw)
        self.assertIn("候補なし", raw)
        self.assertIn("回答保留", raw)
        self.assertIn("未到来", raw)
        self.assertIn("前の試験を再利用", raw)
        self.assertIn("&lt;script&gt;company &amp; name&lt;/script&gt;", raw)
        page = Page()
        page.feed(raw)
        self.assertFalse(page.src)
        self.assertFalse(page.elements & {"script", "link", "form", "iframe", "img"})
        self.assertEqual(len(page.ids), len(set(page.ids)))
        self.assertTrue(all(href.startswith("#") and href[1:] in page.ids for href in page.links))
        self.assertEqual(sum(k.startswith("d20") for k in page.ids), len(self.records))

    def test_zero_difference_or_inconsistent_reports(self):
        for trial in self.records.values():
            if trial["state"] == "complete":
                row = trial["initial"]["rows"]["S01"]
                for role in ("単独", "統括"):
                    row[role] = dict(評価="追跡", 根拠="T1")
        raw = self.render()
        self.assertIn("0.00ポイント", raw)
        self.assertIn("同じ日が5日", raw)
        self.assertEqual(raw.count('class="scale"'), 5)
        saved = scores.summarize(self.source, self.records, self.market)
        saved["trials"] = "a"
        with self.assertRaises(ValueError):
            view.render(self.source, self.records, saved, quality.audit(self.source, self.records))
