from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_filing_view as page
import team_filing_debate as q


class FilingPageTest(unittest.TestCase):
    def setUp(self):
        stamp = "2025-11-08T15:30:01+09:00"
        source = dict(date="2025-11-08", report=dict(stopped=True, cutoff=stamp,
                      rows={"S01": {"name": "<script>例</script>"}}))
        doc = dict(code="12340", url="https://example.org/report.pdf", pages=9, received=stamp,
                   period=["2025-04-01", "2025-09-30"], basis="連結", filing="2025-11-08",
                   current=[0, -1000000], previous=[None, None], comparison="no_period", scope_changed=False)
        docs = dict(source=digest(source), rows={"S01": doc})
        note = dict(kind="waiver", page=5, anchors=["本文の照合箇所"])
        test = dict(claim="covenant", base=["未確定", "不足"], full=["支持", "D1"])
        rows = {"S01": dict(notes=[note], tests=[test])}
        cases = {"S01": dict(signs={}, missing=dict(fundamental="no_period"))}
        data, keys = q.materials(cases, {"S01": {"D1": q.NOTES["waiver"]}}, rows)
        prepared = dict(model="gpt-a"), dict(model="gpt-b"), data, keys, dict(rows=rows)
        old = dict(評価="判断保留", 根拠="留保")
        one = dict(単独=old, 統括=old, 強気="留保", 弱気=None, 再応答=None, リスク=dict(確認="要確認", 注目="仮条件"))
        base = dict(state="complete", logs=[dict(started=stamp)])
        before = dict(base, comparison=dict(rows={"S01": one}, single="留保", lead="留保"))
        after = dict(before, reused=[])
        votes = {order: {stage: {actor: {"S01_1": dict(判定="未確定", 根拠="不足")} for actor in q.ACTORS}
                         for stage in q.STAGES} for order in q.ORDERS}
        first = dict(base, answers=votes, summary=q.summarize(keys, votes))
        arms = {arm: deepcopy(votes) for arm in page.precision.VARIANTS}
        arms["specific"]["reverse"]["reply"]["peer"]["S01_1"] = dict(判定="支持", 根拠="D1")
        extra = dict(base, answers=arms, chosen="S01_1",
                     summary=page.precision.review(keys, dict(original=votes, **arms), "S01_1"))
        self.args = source, docs, prepared, before, first, extra, after, cases

    def test_page_links_and_separate_results(self):
        text = page.render(*self.args)
        self.assertNotIn("<script", text)
        self.assertNotIn("本文の照合箇所", text)
        for word in ("&lt;script&gt;", "report.pdf#page=5", "report.pdf#page=1", "未記載",
                     "主体を明記", "最初の検査", "B・逆順", "支持・D1", "1/4", "融資元の金融機関"):
            self.assertIn(word, text)
        self.assertEqual(text.count('id="S01_1"'), 1)
        self.assertEqual(page.amount(0), "0")
        self.assertEqual(page.amount(-31000000000), "-31,000")
        self.assertEqual(page.amount(None), "未記載")

    def test_missing_unsafe_or_inconsistent_inputs(self):
        for row in [dict(pages=4, url="https://example.org/file"), dict(pages=6, url="file:///local")]:
            with self.assertRaises(ValueError):
                page.pdf(row, 5)
        with self.assertRaises(ValueError):
            page.amount(100)
        for i in (3, 4, 5, 6):
            args = deepcopy(self.args)
            args[i]["state"] = "held"
            with self.assertRaises(ValueError):
                page.render(*args)
        self.args[1]["source"] = "other"
        with self.assertRaises(ValueError):
            page.render(*self.args)

    def test_output_once_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            options = [v for key in ("folder", "sources", "review", "input", "revised") for v in ("--"+key, tmp)]
            path = Path(tmp) / "view.html"
            options.extend(["--out", str(path), "--peer-model", "gpt-b"])
            with patch("team_filing_view.build", return_value="一次"), patch("builtins.print"):
                self.assertEqual(page.main(options), 0)
                with self.assertRaises(FileExistsError):
                    page.main(options)
            self.assertEqual(path.read_text(encoding="utf-8"), "一次")
