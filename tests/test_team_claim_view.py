from copy import deepcopy
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_claim_view as view
import team_reply_watch as watch
from tests.test_team_claim_numbers import data


def fixture():
    reg, original, timeline, market = data()
    data_by_day = dict(date=reg["date"], horizons={})
    actual, expected, etf = {}, {}, {}
    tracker = view.collect(watch.collect(actual), etf)
    for n, obs in timeline.items():
        record = dict(status=obs["status"], last=obs["last"], first=reg["scheduled"][0])
        if n in market:
            tracker(reg, n, market[n])
            record.update(companies={k: v["pct"] for k, v in obs["companies"].items()},
                          benchmark=obs["benchmark_pct"])
            expected[str(n)] = view.numbers.checks.inspect(reg, n, market[n])
        data_by_day["horizons"][str(n)] = record
    data_by_day["horizons"]["5"]["status"] = "no_dialogue"
    bundle = data_by_day, reg, None, None, None
    with patch.object(view.numbers, "original_market", return_value=original):
        numbers = view.evaluate(None, bundle, actual, etf)
    return numbers, reg, data_by_day, expected


class ClaimViewTests(unittest.TestCase):
    def test_original_and_later(self):
        rendered = view.sections(*fixture())
        text = rendered["S01"]
        for phrase in ("直前60日高値 100.0円", "終値 120.0円", "見直す条件", "条件に該当", "根拠を維持",
                       "110円 → 120円", "100円 → 102円", "7.09pt", "売買は含みません"):
            self.assertIn(phrase, text)
        self.assertEqual(text.count("条件に該当"), 1)
        self.assertEqual(text.count("根拠を維持"), 4)
        self.assertIn("営業増益が続かない", rendered["S02"])
        self.assertNotIn("日別の数値", rendered["S02"])
        self.assertEqual(view.sections(None, {}, {}, {}), {})

    def test_status_and_absence(self):
        values = fixture()[0]
        for n in ("1", "5"):
            horizon = values["horizons"][n]
            del horizon["companies"]
            horizon["status"] = "awaiting_data"
        text = view.numbers_table(values, "S01")
        self.assertIn("日足の照合待ち", text)
        self.assertNotIn("始値・終値", text)
        values["horizons"]["1"]["status"] = "not_due"
        self.assertIn("採点時刻前", view.numbers_table(values, "S01"))
        values["initial"]["S01"].update(claim="留保", origin=dict(status="no_claim"))
        self.assertIn("強気の主張なし", view.numbers_table(values, "S01"))

    def test_discrepancy(self):
        original = fixture()
        for key in ("registration", "date", "initial", "company", "summary", "move", "benchmark"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                items = deepcopy(original)
                values = items[0]
                group = values["horizons"]["1"]
                first = group["companies"]["S01"]
                if key in ("registration", "date"):
                    values[key] = digest(key)
                elif key == "initial":
                    values["initial"]["S01"]["claim"] = "T1"
                elif key == "company":
                    first["code"] = "00000"
                elif key == "summary":
                    first["summary"]["first"] = "other"
                else:
                    (group if key == "benchmark" else first)[key]["pct"] += 1
                view.sections(*items)

    def test_adjusted_open(self):
        self.assertEqual(view.quote(None), "日足不足")
        self.assertIn("期末基準 50円", view.quote(dict(open=100, adjusted="50.00", close=52, pct=4)))
        self.assertNotIn("期末基準", view.quote(dict(open=100, adjusted="100.00", close=104, pct=4)))
        self.assertEqual(view.money(1200.5), "1,200.5円")
