from collections import defaultdict, deque
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_screen_history as screen


def market(n=9):
    calendar = [(date(2025, 1, 1)+timedelta(days=i)).isoformat() for i in range(103)]
    codes = [f"{1000+i}0" for i in range(n)]
    listing = {k: {"CoName": "試験会社"+k} for k in codes}
    origin = calendar[99]
    days = {}
    rolling = defaultdict(lambda: deque(maxlen=100))
    for i, day in enumerate(calendar):
        quotes = {}
        for k in codes:
            price = 300 if i < 99 else 330+(i-99)*5
            volume = 500000 if i < 99 else 2000000
            row = dict(Date=day, Code=k, O=price, H=price+2, L=price-2, C=price, Vo=volume,
                       Va=price*volume, AdjFactor=1)
            quotes[k] = row
            if i < 100:
                rolling[k].append(screen.light_day.checked_bar(row))
        days[day] = listing, set(codes), quotes
    series = screen.history.history_series(rolling, codes, calendar[:100])
    packet = screen.history.candidate_rows(series, listing, origin, calendar[0])
    source = dict(date=calendar[-1], calendar=calendar, packets={origin: packet})
    spec = dict(date=calendar[-1], calendar=calendar, dates=[origin], first=origin)
    return days, source, spec


class TestScreenHistory(unittest.TestCase):
    def test_monthly_rerun_and_future_independence(self):
        days, source, spec = market()
        origin, tomorrow, later, last = spec["calendar"][-4:]
        rows = screen.reconstruct(spec, source, days.__getitem__)
        self.assertEqual(list(rows), spec["calendar"][-4:])
        self.assertEqual([len(rows[origin][k]) for k in screen.STAGES], [9, 9, 9, 9, 5])
        self.assertEqual([len(rows[tomorrow][k]) for k in screen.STAGES], [9, 9, 9, 0, 0])
        self.assertEqual(rows[origin]["shown"], [v["code"] for v in source["packets"][origin]["rows"].values()])
        days[later][1].remove("10010")
        days[last][2]["10020"].update({k: None for k in screen.light_day.FIELDS})
        other = screen.reconstruct(spec, source, days.__getitem__)
        self.assertEqual(rows[origin], other[origin])
        self.assertEqual(rows[tomorrow], other[tomorrow])
        self.assertNotIn("10010", other[later]["continuous"])
        self.assertNotIn("10010", other[last]["continuous"])
        self.assertNotIn("10020", other[last]["continuous"])
        old = deepcopy(source)
        old["packets"][origin]["candidates"] -= 1
        with self.assertRaises(ValueError):
            screen.reconstruct(spec, old, days.__getitem__)

    def test_split_missing_and_date_changes(self):
        days, source, spec = market(1)
        full = spec["calendar"][:100]
        raw = [days[d][2]["10000"] for d in full]
        raw[79].update(AdjFactor=0.5, ExRT="1")
        items = {"10000": [screen.light_day.checked_bar(v) for v in raw]}
        result = screen.series_for_day(items, items, full)
        self.assertEqual(result, screen.history.history_series(items, items, full))
        self.assertEqual(result["10000"][78].ac, 150)
        self.assertEqual(result["10000"][78].av, 1000000)
        self.assertEqual(screen.series_for_day({"10000": items["10000"][:-1]}, items, full), {})
        with self.assertRaises(ValueError):
            screen.series_for_day(items, items, full[:-1])
        wrong = full[:]
        wrong[49] = full[48]
        with self.assertRaises(ValueError):
            screen.series_for_day(items, items, wrong)
        raw[65]["Date"] = full[33]
        with self.assertRaises(ValueError):
            screen.reconstruct(spec, source, days.__getitem__)

    def test_normal_offline_entry_and_tamper(self):
        days, source, spec = market(2)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            args = ["--folder", temp, "--as-of", spec["date"], "--from-month", "2025-04-01"]
            hashed = dict.fromkeys(spec["calendar"])
            with patch.object(screen, "inputs", return_value=(root, spec, source, hashed)), \
                    patch.object(screen.history, "one_day", side_effect=lambda folder, d, hashes: days[d]), \
                    patch("builtins.print"):
                self.assertEqual(screen.main(args+["--save"]), 0)
                self.assertEqual(screen.main(args), 0)
                target = root / "screen-history" / (spec["date"]+".json")
                self.assertEqual(screen.read(target)["models"], 0)
                target.write_text("{}", encoding="utf-8")
                with self.assertRaises(ValueError):
                    screen.main(args)
                with self.assertRaises(ValueError):
                    screen.main(args+["--save"])
