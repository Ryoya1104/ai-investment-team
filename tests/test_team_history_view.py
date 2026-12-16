from copy import deepcopy
from html.parser import HTMLParser
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import team_history_score as scoring
import team_history_trial as trial
import team_history_view as page
import team_exchange as ex
from tests.test_team_exchange import Script
from tests.test_team_history_trial import source
from tests.test_team_prices import bar


def sample():
    data = source()
    reports = {}
    prices = {d: {c: bar(d, c, 100, 106) for c in ("90120", "13060")} for d in data["calendar"]}
    for d, packet in data["packets"].items():
        if packet["rows"]:
            packet["rows"]["S01"]["name"] = '企業 <img src="text"> & "a"'
        cases = ex.public_cases(packet["rows"], include_flat=True)
        fake = Script()
        record = trial.examine(cases, lambda actor, job: fake(job))
        if cases:
            row = record["initial"]["rows"]["S01"]
            for role in ("単独", "統括"):
                row[role] = dict(評価="追跡", 根拠="T1")
        reports[d] = dict(record, logs=[])
    group = dict(original=deepcopy(reports), guarded=deepcopy(reports))
    primary = group["original"]
    primary[min(primary)] = dict(state="held", logs=[])
    revised = group["guarded"]
    revised[min(revised)]["automatic"] = ["S01"]
    runs = {k: scoring.summarize(data, result, prices) for k, result in group.items()}
    return data, dict(runs=runs, checksum="a"*64), group


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.links, self.tags = [], [], []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if "id" in fields:
            self.ids.append(fields["id"])
        if "href" in fields:
            self.links.append(fields["href"])
        self.tags.append(tag)


class ViewTest(unittest.TestCase):
    def test_one_page_both_versions_private_names_and_actual_counts(self):
        data, series, group = sample()
        html = page.render(data, series, group)
        refs = References()
        refs.feed(html)
        self.assertFalse(set(refs.tags) & {"script", "link", "form", "img", "iframe"})
        self.assertEqual(len(refs.ids), len(set(refs.ids)))
        self.assertEqual(refs.tags.count("article"), 7)
        for url in refs.links:
            self.assertTrue(url.startswith("#"))
            self.assertIn(url[1:], refs.ids)
        for item in ("5/7日", "6/7日", "候補なし", "回答の不足", "逆張りを機械保留", "応答後のB",
                     "企業 &lt;img", "+6.00%", "共通 5件", "比較なし", "0.00ポイント",
                     "20営業日", "資料", "B 逆順", "9012", "選択なし"):
            self.assertIn(item, html)
        self.assertNotIn("指定なし", html)
        self.assertNotIn("90120", html)
        self.assertEqual(page.number(None), "未測定")

    def test_empty_comparison_never_shown_as_flat_result(self):
        data, series, group = sample()
        base = series["runs"]["original"]
        chosen = page.first_comparison(base)
        chosen.clear()
        chosen["days"] = 0
        self.assertIn("比較できる日はありません", page.summary(base))
        self.assertIn("未測定", page.numbers(base))
        self.assertNotIn("0.00", page.numbers(base))
        self.assertIn("比較なし", page.horizon_row("テスト", chosen, 7))

    def test_each_date_excluded_once_and_no_unpaired_sample(self):
        rows = {"2025-01-05": {"delta": 1}, "2025-01-06": {"delta": -5}, "2025-01-07": {"delta": 7}}
        summary = {"horizons": {"5": {"comparisons": {"initial": {"paired": rows}}}}}
        html = page.influence(summary)
        for text in ("-2.00ポイント", "+4.00ポイント", "+1.00ポイント", "結果を見てから"):
            self.assertIn(text, html)
        self.assertEqual(html.count('<a href="#d'), 3)
        rows.pop("2025-01-05")
        rows.pop("2025-01-06")
        self.assertEqual(page.influence(summary), "")

    def test_local_cli_uses_verified_scores_and_refuses_overwrite(self):
        data, series, group = sample()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "check.html"
            args = ["--folder", tmp, "--out", str(target), "--as-of", data["date"]]
            with patch.object(page, "root_dir", return_value=Path(tmp)), \
                    patch.object(page, "private_folder", return_value=Path(tmp)), \
                    patch.object(page.history, "freeze", return_value=data), \
                    patch.object(page.scoring, "evaluate", return_value=(series, group)) as verify, \
                    patch("subprocess.run", side_effect=AssertionError), patch("sys.stderr"), patch("sys.stdout"):
                page.main(args)
                self.assertEqual(target.read_text(encoding="utf8"), page.render(data, series, group))
                with self.assertRaises(SystemExit):
                    page.main(args)
                verify.assert_called_once_with(Path(tmp), Path(tmp), data)
