from dataclasses import replace
import unittest

import team_issue_path as issues
from tests.test_team_hypotheses import history


def trial(bars, *keys):
    return issues.trace(bars, "12340", bars[99].date, [b.date for b in bars[100:]], keys)


class IssuePathTest(unittest.TestCase):
    def test_daily_high_and_splits_use_only_information_to_date(self):
        series = history([100]*99 + [99, 100, 110, 109, 55, 56])
        series[103] = replace(series[103], factor=0.5, exrt="1")
        result = trial(series, "B1")["B1"]
        self.assertEqual(result["values"], [0, 1, -1, 0, 1])
        self.assertEqual(result["first"], series[101].date)
        early = trial(series[:102], "B1")["B1"]
        self.assertEqual(early["values"], result["values"][:2])
        # その時点までの直近の高値に対しては反落している。
        self.assertIn("未満", issues.observation("B1", trial(series[:103], "B1")["B1"]))

    def test_ma_comparison_and_missing_volume_information(self):
        bars = history([100]*99 + [50, 200, 40])
        data = trial(bars, "T1", "T2", "T3", "T4")
        for row in data.values():
            self.assertEqual(row["values"], [1, -1])
            self.assertEqual(row["first"], bars[100].date)
        bars = history([100]*98 + [110, 110] + [105]*21)
        bars[98] = replace(bars[98], volume=50)
        bars[99] = replace(bars[99], volume=500)
        row = trial(bars, "T5")["T5"]
        self.assertEqual(row["values"][0], -1)
        self.assertIsNone(row["values"][-1])
        self.assertIn("比較不能", issues.observation("T5", row))
        self.assertGreater(row["missing"], 0)
        self.assertIsNone(row["first"])

    def test_volume_and_close_position_are_separate_checks(self):
        bars = history([100]*99 + [96, 99, 98])
        bars[99] = replace(bars[99], o=100, h=101, l=95, volume=50)
        bars[100] = replace(bars[100], o=95, h=100, l=95, volume=120)
        result = trial(bars, "B2", "B3", "F1", "F5")
        self.assertEqual(result["B2"]["values"], [1, 1])
        self.assertEqual(result["B3"]["values"], [1, 0])
        self.assertEqual(result["F5"]["status"], "needs_filing")
        self.assertEqual(result["F1"]["status"], "needs_filing")
        with self.assertRaises(ValueError):
            trial(bars, "N1")
        with self.assertRaises(ValueError):
            trial(bars, "T5")

    def test_unknown_series_bad_origin_and_wrong_dates(self):
        bars = history([100]*99 + [96, 100, 90])
        rows = issues.trace(None, "12340", bars[99].date, [], ["T1", "F1"])
        self.assertEqual(rows["T1"]["status"], "missing")
        self.assertEqual(rows["F1"]["status"], "needs_filing")
        with self.assertRaises(ValueError):
            issues.trace(bars, "12340", bars[99].date, [bars[-1].date], ["T1"])
        with self.assertRaises(ValueError):
            trial(bars, "B3")
        bars[-1] = replace(bars[-1], code="99880")
        with self.assertRaises(ValueError):
            trial(bars, "B1")

    def test_display_and_topic_coverage(self):
        reg = dict(date="2024-04-09", initial=dict(rows=dict(S01=dict(code="12340"))), scheduled=["2024-04-10"])
        source = dict(S01=dict(name="例 <b>"))
        detail = dict(observation="観測", check="次の確認", before=True, after=False)
        data = dict(S01=dict(T1=detail, F2=detail))
        result = issues.inspect(reg, 1, {"12340": history([100]*99 + [98, 102])}, data)
        text = issues.block(data, source, {1: result})
        self.assertIn("上回る", text)
        self.assertIn("最初に上回った日", text)
        self.assertIn("決算の確認が必要", text)
        self.assertIn("例 &lt;b&gt;", text)
        self.assertIn("後日の日足で確認", issues.block(data, source, {}))
        self.assertEqual(issues.block({}, source, {}), "")
        with self.assertRaises(ValueError):
            issues.inspect(reg, 1, {}, dict(S02=detail))
