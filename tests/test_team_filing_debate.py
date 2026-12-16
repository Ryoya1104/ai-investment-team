from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from swing.forward import digest
import team_filing_debate as debate
from tests.test_team_risk_probe import answer, records


class FilingDebateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.cases = {"S01": dict(signs={"F1": 1, "F2": 1, "T1": 1}, name="個社の名前"),
                      "S02": dict(signs={}, missing=dict(fundamental="no_period"))}
        self.facts = {"S01": {"D1": debate.NOTES["split"]}, "S02": {"D1": debate.NOTES["loss"]}}
        self.paper = dict(rows={
            "S01": dict(tests=[dict(claim="all_units", base=["未確定", "不足"], full=["矛盾", "D1"])]),
            "S02": dict(tests=[dict(claim="current_loss", base=["未確定", "不足"], full=["支持", "D1"])])},
            local="個社の名前", anchors=["独自の抜粋"], url="https://example.org")
        data, keys = debate.materials(self.cases, self.facts, self.paper["rows"])
        self.plan = dict(date="2025-04-14", source_sha256="source", settings={}, model="gpt-a")
        self.args = self.out, self.plan, dict(self.plan, model="gpt-b"), data, keys, self.paper
        self.jobs = {}

    def run_debate(self, model, job):
        label = (model, job["name"])
        self.assertNotIn(label, self.jobs)
        self.jobs[label] = job
        value = {"S01_1": dict(判定="未確定", 根拠="不足"), "S02_1": dict(判定="未確定", 根拠="不足")}
        if job["name"].startswith("initial") and model == "gpt-b":
            value["S01_1"] = dict(判定="支持", 根拠="F1")
        if not job["name"].startswith("initial"):
            value["S01_1"] = dict(判定="矛盾", 根拠="D1")
            value["S02_1"] = dict(判定="支持", 根拠="D1")
            if model == "gpt-a" and job["name"] == "reply_reverse":
                value["S01_1"]["根拠"] = "F1"
            if model == "gpt-b" and job["name"].startswith("objection"):
                value["S02_1"] = dict(判定="未確定", 根拠="不足")
        return answer(model, json.dumps(value))

    def test_replay_both_directions_scoring_and_boundary(self):
        start = digest(self.args[-1])
        held, n = debate.conduct(*self.args, 6, self.run_debate)
        self.assertEqual((n, held["stop_reason"]), (6, "limit"))
        done, n = debate.conduct(*self.args, 10, self.run_debate)
        self.assertEqual((n, done["state"], len(done["logs"])), (10, "complete", 16))
        self.assertEqual(done["summary"]["initial"]["overclaim"], 2)
        self.assertEqual(done["summary"]["reply"],
                         dict(n=8, grade=8, both=7, changed=0, proof_changed=1, overclaim=0))
        self.assertEqual(digest(self.paper), start)
        self.assertEqual(debate.conduct(*self.args), (done, 0))
        self.assertEqual(debate.conduct(*self.args, 16, self.run_debate), (done, 0))
        for (model, name), job in self.jobs.items():
            rows = records(job)
            self.assertNotIn("T1", job["prompt"])
            for hidden in ("個社の名前", "独自の抜粋", "https://", "full", "base", "keys", "grade"):
                self.assertNotIn(hidden, job["prompt"])
            initial = name.startswith("initial")
            self.assertEqual("D1" in job["prompt"], not initial)
            self.assertEqual("F1" in rows["S02_1"]["資料"], False)
            if not initial:
                self.assertEqual(rows["S01_1"]["資料"]["D1"], debate.NOTES["split"])
                self.assertEqual(rows["S02_1"]["資料"]["D1"], debate.NOTES["loss"])
            if name.startswith("objection"):
                self.assertEqual(rows["S01_1"]["相手の初回"]["判定"], "支持" if model == "gpt-a" else "未確定")
            if name.startswith("reply"):
                self.assertEqual(rows["S01_1"]["自分の初回"]["判定"], "未確定" if model == "gpt-a" else "支持")
                self.assertEqual(rows["S02_1"]["相手の再検討"]["判定"], "未確定" if model == "gpt-a" else "支持")
            if name.startswith("evidence"):
                self.assertEqual(set(rows["S01_1"]), {"資料", "主張"})
            if name.endswith("_reverse"):
                source = deepcopy(self.jobs[(model, name.replace("_reverse", "_forward"))]["schema"])
                for row in source["properties"].values():
                    for field in row["properties"].values():
                        field["enum"].reverse()
                self.assertEqual(job["schema"], source)
        changed = dict(self.paper, local="別の文書")
        with self.assertRaises(ValueError):
            debate.conduct(*self.args[:-1], changed)

    def test_unknown_claim_outside_evidence_and_bad_rubric(self):
        with self.assertRaises(ValueError):
            debate.materials(self.cases, dict(self.facts, S02=dict(D1="外部の文章")), self.paper["rows"])
        for invalid in (["未確定", "F2"], ["支持", "不足"], ["矛盾", "F2"], ["支持", "D1", "D1"]):
            self.paper["rows"]["S02"]["tests"][0]["full"] = invalid
            with self.assertRaises(ValueError):
                debate.materials(self.cases, self.facts, self.paper["rows"])

    def test_bad_answer_not_resubmitted(self):
        with self.assertRaises(ValueError):
            debate.conduct(*self.args, 17, self.run_debate)
        held, n = debate.conduct(*self.args, 16, lambda model, job: answer(model, "{}"))
        self.assertEqual((held["state"], n), ("held", 1))
        self.assertEqual(debate.conduct(*self.args, 16, self.run_debate), (held, 0))
        self.assertFalse(self.jobs)

    def test_verify_page_and_unique_passage(self):
        page = Mock()
        page.extract_text.return_value = "同じ資料の前期欄 １２３"
        pdf = Mock(pages=[page])
        item = dict(kind="shift", page=1, anchors=["同じ資料の前期欄123"])
        self.assertEqual(debate.snippets(pdf, [item]), {"D1": debate.NOTES["shift"]})
        for update in (dict(page=0), dict(page=2), dict(anchors=[]), dict(anchors=["別の資料の金額"]),
                       dict(kind="unknown")):
            with self.assertRaises(ValueError):
                debate.snippets(pdf, [dict(item, **update)])
        page.extract_text.return_value *= 2
        with self.assertRaises(ValueError):
            debate.snippets(pdf, [item])
