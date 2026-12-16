from collections import deque
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import light_rehearsal
import team_history as history
from tests.test_team_prices import bar


class HistoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        td = tempfile.TemporaryDirectory()
        cls.addClassCleanup(td.cleanup)
        cls.root = Path(td.name)
        records, _ = light_rehearsal.run(cls.root)
        cls.anchor = records[-1][0]["date"]
        cls.data = history.freeze(cls.root, cls.root / "trial", cls.anchor, save=True)

    def test_asof_map_offline_and_no_future_answers(self):
        with patch("subprocess.run", side_effect=AssertionError), patch("urllib.request.urlopen", side_effect=AssertionError):
            self.assertEqual(self.data, history.freeze(self.root, self.root / "trial", self.anchor))
        days = self.data["calendar"]
        packets = self.data["packets"]
        self.assertEqual(list(packets), days[99:130:5])
        self.assertEqual(len(packets), 7)
        self.assertTrue(any(not v["rows"] for v in packets.values()))
        self.assertTrue(any(v["rows"] for v in packets.values()))
        for d, record in packets.items():
            self.assertEqual(days.index(d)-days.index(record["start"]), 99)
            self.assertLessEqual(len(record["rows"]), 5)
            for row in record["rows"].values():
                case = row["research"]
                self.assertEqual(case["screen"], {"status": "unknown_schedule"})
                self.assertEqual(set(case["missing"]), {"news", "fundamental"})
                self.assertTrue(all(k[0] in "TBR" for k in case["signals"]))
        for days_wrong in (days[:-1], days[:1]+days[:-1], days[::-1]):
            with self.assertRaises(ValueError):
                history.origins(days_wrong)

    def test_future_split_and_delisting_cannot_change_earlier_day(self):
        source = {}
        days = self.data["calendar"]
        hashes = {d: None for d in days}

        def stream(root, d, check):
            fixture = source[d]
            listed = {"12340"} if fixture["listed"] else {"23450"}
            return {c: {"CoName": "test"} for c in listed}, listed, {c: fixture["bars"][c] for c in listed}
        for i, d in enumerate(days):
            close = 502 if i == 99 else 500
            source[d] = dict(listed=True, bars={code: dict(Date=d, Code=code, O=500, H=close+1, L=499,
                                                            C=close, Vo=200000, Va=100000000, AdjFactor=1)
                                                for code in ("12340", "23450")})
        with patch("team_history.verified", return_value=(days, hashes, "ref")), \
                patch("team_history.one_day", side_effect=stream):
            first = history.restore(None, days[-1])["packets"][days[99]]
            self.assertTrue(first["rows"])
            source[days[100]]["bars"]["12340"].update(AdjFactor=0.5, ExRT="1")
            for d in days[101:]:
                source[d]["listed"] = False
            second = history.restore(None, days[-1])["packets"]
            self.assertEqual(first, second[days[99]])
            self.assertEqual(second[days[104]]["continuous"], 0)

    def test_malformed_or_missing_window(self):
        start = date(2024, 1, 1)
        days = [(start + timedelta(days=i)).isoformat() for i in range(100)]
        bars = deque(bar(d, "12340", 100, 120) for d in days)
        self.assertEqual(len(history.history_series({"12340": bars}, {"12340"}, days)), 1)
        bars[2] = bars[1]
        with self.assertRaises(ValueError):
            history.history_series({"12340": bars}, {"12340"}, days)
        bars.pop()
        self.assertFalse(history.history_series({"12340": bars}, {"12340"}, days))

    def test_integrity_and_protocol_are_checked(self):
        days, hashes, _ = history.verified(self.root, self.anchor)
        day = days[0]
        with self.assertRaises(ValueError):
            history.one_day(self.root, day, (b"other", hashes[day][1]))
        with patch("team_history.CAP", 4), self.assertRaises(ValueError):
            history.freeze(self.root, self.root / "trial", self.anchor)
        with patch("team_history.read_snapshot") as read:
            entries = [{"Code": "13060", "Date": day}, {"Code": "12340", "Date": day, "MktNm": "プライム"}]
            read.side_effect = [({"rows": entries}, b"a"), ({"rows": entries[:1]}, b"b")]
            with self.assertRaises(ValueError):
                history.one_day(self.root, day, (b"a", b"b"))
