from copy import deepcopy
import json
import unittest

from swing.forward import digest
import team_lead_review_view as page
from tests.test_team_rebuttal import run, sources


class LeadViewTest(unittest.TestCase):
    def setUp(self):
        start, later, topics, rounds = sources()
        items = page.lead.debate.prepare(start, later, topics, rounds)
        report, _ = run(items)
        old = {"S01": {key: dict(entry="未選択", before=True, after=False, response=rounds["response"]["S01_"+key]["応答"])
                       for key in topics["S01"]["論点"]}}
        rows = page.lead.brief.build_day(dict(horizon=5), report, old)
        self.day = d = "2026-04-01"
        record = dict(rows=rows, source=digest(report))
        data = page.lead.prepare(record, report, {"S01": ["SigChgInC"]})
        spec = dict(date=d, source=digest(record), subjects=digest(data), cutoff=d, sessions=[])
        self.packets = {d: (spec, data)}
        self.records = {d: record}
        self.names = {d: {"S01": "<会社名>", "S02": "別会社"}}

        def answer(actor, job):
            row = dict(仮説="判断保留", 次に重視="F5", 選択理由="資料不足を確認", **data["S01"]["expected"])
            if actor == "peer":
                row.update(仮説="支持を弱める")
            if job["name"] == "discussion":
                row["F5"] = "下回る"
            return json.dumps({"S01": row})

        logs = [dict(actor=k) for k in page.lead.ACTORS for _ in range(8)]
        self.reports = {d: dict(page.lead.review(data, answer), logs=logs, protocol=digest(spec))}

    def test_markers_counts_and_note(self):
        html = page.render(self.packets, self.reports, self.records, self.names)
        for text in ("見方に差", "要照合", "別会社", "連結に加わった会社", "&lt;会社名&gt;", "注記の寄与"):
            self.assertIn(text, html)
        for text in ("<会社名>", "<script"):
            self.assertNotIn(text, html)
        stats, shifts = page.aggregate(self.reports)
        self.assertEqual(stats["checked"]["仮説"], 1)
        self.assertEqual(stats["checked"]["correct"], 20)
        self.assertEqual(stats["discussion"]["unsupported"], 2)
        self.assertEqual(shifts["discussion_checked"]["fixed"], 2)

    def test_no_incomplete_or_changed_report(self):
        bad = deepcopy(self.reports)
        bad[self.day]["stats"]["checked"]["correct"] = 0
        for reports in (bad, {}, {self.day: dict(state="held")}):
            with self.assertRaises(ValueError):
                page.render(self.packets, reports, self.records, self.names)
