from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from swing.forward import digest
import team_live_filing_view as view
from tests.test_team_forward_filings import data, capture, CLOSE, EVENING, NIGHT, final


def records(root, at):
    origin, reg, past = data()
    info = origin["companies"]["S01"]
    info.update(current="2026-02-02T15:00:00+09:00", previous="2025-02-03T15:00:00+09:00",
                received="2026-05-09T00:45:09+09:00")
    origin["included"] = {}
    reg["initial"]["rows"]["S01"].update(claim="F2", single={"根拠": "F1"},
                                         lead={"根拠": "F3"}, risk={"注目": "F5"})
    reg["checksum"] = origin["registration"] = digest(reg["initial"])
    reg["scheduled"].extend([(CLOSE+timedelta(days=i)).date().isoformat() for i in range(5, 20)])
    return view.filings.follow_up(root, reg, origin, past, at), reg


class FilingViewTests(unittest.TestCase):
    def setUp(self):
        place = TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = Path(place.name)

    def page(self, at):
        return view.sections(*records(self.root, at))["S01"]

    def test_initial_and_following_values(self):
        capture(self.root, [final(OP="1")])
        page = self.page(EVENING)
        for text in ("営業損益", "12円 → 20円", "+66.67%", "20円 → 1円", "リスクの注目（有無のみ）",
                     "注記あり", "主張を見直す条件に該当", "当期の発表　2026/02/02 15:00:00",
                     "受信　2026/05/11 18:30:00", "2026/05/09 00:45:09", "夕方版",
                     "通期営業利益の会社予想", "2026-03-31 期末の予想"):
            self.assertIn(text, page)
        self.assertEqual(page.count("主張を見直す条件に該当"), 1)
        first, reg = records(self.root, EVENING)
        first["origin"]["included"] = {"S01": ["MatChgSub"]}
        self.assertNotIn("有無のみ", view.sections(first, reg)["S01"])

    def test_no_release_and_no_receipt(self):
        self.assertIn("期日未到来", self.page(CLOSE-timedelta(minutes=1)))
        self.assertIn("日別の開示を確認する時刻前", self.page(CLOSE))
        self.assertIn("未受信", self.page(EVENING))
        capture(self.root, [final(DiscTime="15:30:01")])
        page = self.page(EVENING)
        self.assertIn("この会社の公表なし", page)
        self.assertIn("最終日引け後の1件は別枠", page)
        self.assertNotIn("見直し条件には該当せず", page)
        self.assertIn("夜間版の受信待ち", self.page(NIGHT))
        self.assertNotIn("この会社の公表なし", self.page(NIGHT))
        self.assertIn("前年同期の資料不足", view.baseline(dict(values={}, reason="no_period")))

    def test_mixed_companies_dates_and_roles(self):
        capture(self.root, [final()])
        state, reg = records(self.root, EVENING)
        for path in (("origin", "registration"), ("horizons", "1", "last"),
                     ("horizons", "1", "companies", "S01", "code"),
                     ("origin", "companies", "S01", "used", "統括")):
            data = deepcopy(state)
            cursor = data
            for k in path[:-1]:
                cursor = cursor[k]
            cursor[path[-1]] = "other"
            with self.subTest(path=path), self.assertRaises(ValueError):
                view.sections(data, reg)
