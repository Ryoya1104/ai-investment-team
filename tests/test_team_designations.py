from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest, JST
import team_designations as review


def pages(root, replace=None):
    root.mkdir(exist_ok=True)
    for i, file in enumerate(review.FILES):
        y = 2026-i
        html = (f'<option value="{review.PREFIX}{file}" selected>{y}年</option>'
                '<table><thead><tr><th>指定年月日</th><th>銘柄名</th><th>コード</th>'
                '<th>市場区分<sup>（注）</sup></th><th>解除年月日</th><th>内容</th><th>備考</th></tr></thead>'
                f'<tbody><tr><td>{y}/01/05</td><td>例</td><td>20{i}A</td>'
                '<td>プライム</td><td>-</td><td>監理銘柄（確認中）指定</td>'
                '<td><p>文章とリンク</p></td></tr></tbody></table>')
        if replace and not i:
            html = html.replace(*replace)
        raw = html.encode()
        (root / file).write_bytes(raw)
        meta = dict(time="2026-01-10T07:30:00+09:00", url=review.HOME+file, sha256=sha256(raw).hexdigest())
        (root / (file+".json")).write_text(json.dumps(meta), encoding="utf-8")


def subject(day):
    rows = dict(S01=dict(name="例", code="200A0"), S02=dict(name="例2", code="201A0"),
                S03=dict(name="例3", code="12340"))
    return dict(date=day, calendar=[day], packets={day: dict(date=day, rows=rows)}, overlap=[])


class TestDesignations(unittest.TestCase):
    def test_ignore_later_facts(self):
        sign = date(2025, 12, 11), "checking", date(2026, 2, 3)
        decision = date(2026, 3, 5), "delisting", None
        events = [sign, decision]
        feb = review.as_of(events, date(2026, 2, 1))
        self.assertEqual(feb, dict(status="checking", history=[dict(day="2025-12-11", kind="checking")]))
        self.assertEqual(feb, review.as_of([(*sign[:2], None)], date(2026, 2, 1)))
        self.assertEqual(review.as_of(events, sign[0])["status"], "same_day")
        self.assertEqual(review.as_of(events, sign[2])["status"], "same_day")
        self.assertEqual(review.as_of(events, date(2026, 2, 4))["status"], "released")
        self.assertEqual(review.as_of(events, decision[0])["status"], "same_day")
        self.assertEqual(review.as_of(events, date(2026, 3, 6))["status"], "delisting")
        self.assertEqual(review.as_of([(sign[0], "review", None), decision],
                                      date(2026, 3, 6))["status"], "delisting")
        self.assertEqual(review.as_of(events, date(2025, 12, 10)), dict(status="none", history=[]))

    def test_normal_entry_replays_and_detects_changes(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            pages(root)
            day = "2026-01-05"
            history = root / (day+".json")
            sample = subject(day)
            history.write_text(json.dumps(dict(sample, checksum=digest(sample))), encoding="utf-8")
            args = ["--history", str(history), "--archive", str(root), "--folder", str(root)]
            load = review.load_pages
            with patch.object(review, "load_pages", side_effect=lambda f: load(f, datetime(2026, 1, 11, tzinfo=JST))):
                self.assertEqual(review.main(args+["--save"]), 0)
                self.assertEqual(review.main(args), 0)
                path = root / "designations" / "monthly" / history.name
                result = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(result["counts"], dict(same_day=1, checking=1, none=1))
                self.assertTrue(result["retrospective"])
                self.assertFalse(result["orders"] or result["changes_priority"])
                changed = subject(day)
                changed["packets"][day]["rows"]["S02"]["name"] = "改変"
                history.write_text(json.dumps(dict(changed, checksum=digest(sample))), encoding="utf-8")
                with self.assertRaises(ValueError):
                    review.main(args)
                history.write_text(json.dumps(dict(changed, checksum=digest(changed))), encoding="utf-8")
                with self.assertRaises(ValueError):
                    review.main(args+["--save"])
                self.assertEqual(result, json.loads(path.read_text(encoding="utf-8")))

    def test_bad_pages(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            now = datetime(2026, 1, 11, tzinfo=JST)
            for pair in [("コード", "名前"), ("2026年", "2025年"), ("2026/01/05", "2025/01/05"),
                         ("2026/01/05", "2026/01/12"), ("200A", "200"), ("監理銘柄", "新しい区分"),
                         ("<td>-</td>", "<td>2026/01/01</td>"), ("<td>例</td>", ""),
                         ("</tbody>", "<tr><td>破損</td></tr></tbody>")]:
                with self.subTest(pair=pair), self.assertRaises(ValueError):
                    pages(root, pair)
                    review.load_pages(root, now)
            pages(root)
            with self.assertRaises(ValueError):
                review.load_pages(root, datetime(2026, 1, 9, tzinfo=JST))
            path = root / "01.html.json"
            meta = json.loads(path.read_text())
            for key, value in (("time", "2026-01-10T05:00:00"), ("url", "https://invalid.example/01.html"),
                               ("time", "2026-01-11T00:00:00+09:00"), ("sha256", "0"*64)):
                path.write_text(json.dumps({**meta, key: value}))
                with self.assertRaises(ValueError):
                    review.load_pages(root, now)
            path.write_text(json.dumps(meta))
            (root / review.FILES[-1]).unlink()
            with self.assertRaises(FileNotFoundError):
                review.load_pages(root, now)

    def test_date_bounds_and_duplicate_codes(self):
        day = "2026-01-02"
        rows = subject(day)["packets"][day]["rows"]
        scope = dict(first="2022-01-01", through=day)
        for d in ("2021-12-31", "2026-01-03"):
            with self.assertRaises(ValueError):
                review.compare((day, "history", "source", {d: rows}), (scope, {}))
        for code in ("201A0", "200A1", "200A"):
            rows["S01"]["code"] = code
            with self.assertRaises(ValueError):
                review.compare((day, "history", "source", {day: rows}), (scope, {}))

    def test_live_only_with_matching_registry(self):
        day = "2026-01-02"
        raw = dict(date=day, report=dict(rows=dict(S01=dict(name="会社"))))
        initial = dict(source=digest(raw), rows=dict(S01=dict(code="12340")))
        with patch.object(review.team_inputs, "load", return_value=raw), \
                patch.object(review.team_forward, "load", return_value=dict(date=day, initial=initial)):
            self.assertEqual(review.live(None, None)[3][day]["S01"]["code"], "12340")
            initial["source"] = "different"
            with self.assertRaises(ValueError):
                review.live(None, None)
