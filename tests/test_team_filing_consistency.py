from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from swing.forward import digest
import team_filing_consistency as probe
import team_filing_debate as debate
from tests.test_team_risk_probe import answer, records


class PrecisionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.plan = dict(date="2025-08-01", source_sha256="source", settings={}, model="gpt-a")
        self.paper = dict(rows={
            "S01": dict(notes=[dict(kind="waiver", anchors=["借入先金融機関との合意"])],
                        tests=[dict(claim="covenant", base=["未確定", "不足"], full=["支持", "D1"]),
                               dict(claim="profit", base=["支持", "F2"], full=["支持", "F2"])]),
            "S02": dict(notes=[dict(kind="split")],
                        tests=[dict(claim="all_units", base=["未確定", "不足"], full=["矛盾", "D1"])])})
        cases = {"S01": dict(signs={"F2": 1}), "S02": dict(signs={"F1": 1})}
        notes = {k: {"D1": debate.NOTES[v["notes"][0]["kind"]]} for k, v in self.paper["rows"].items()}
        data, keys = debate.materials(cases, notes, self.paper["rows"])
        self.args = self.out, self.plan, dict(self.plan, model="gpt-b"), data, keys, self.paper
        self.jobs = {}
        self.before, n = debate.conduct(*self.args, 16, self.runner)
        self.assertEqual(n, 16)

    def runner(self, model, job):
        name = job["name"]
        self.jobs[model, name] = job
        held = dict(判定="未確定", 根拠="不足")
        value = {"S01_1": held, "S01_2": dict(判定="支持", 根拠="F2"), "S02_1": held}
        if not name.startswith("initial"):
            value["S02_1"] = dict(判定="矛盾", 根拠="D1")
            if name.startswith("specific") or model == "gpt-b":
                value["S01_1"] = dict(判定="支持", 根拠="D1")
        return answer(model, json.dumps(value))

    def test_pair_order_and_replay_with_same_initial_exchange(self):
        old = digest(self.before)
        held, n = probe.conduct(*self.args, 4, self.runner)
        self.assertEqual((held["stop_reason"], n), ("limit", 4))
        result, n = probe.conduct(*self.args, 20, self.runner)
        self.assertEqual((n, len(result["logs"]), result["chosen"]), (20, 24, "S01_1"))
        self.assertEqual(probe.conduct(*self.args), (result, 0))
        self.assertEqual(probe.conduct(*self.args, 24, self.runner), (result, 0))
        self.assertEqual(digest(debate.conduct(*self.args)[0]), old)
        self.assertEqual(result["summary"]["repeat"], result["summary"]["original"])
        self.assertEqual(result["summary"]["specific"]["reply"]["selected"], 4)
        self.assertEqual(result["summary"]["repeat"]["reply"]["selected"], 2)
        for order, stage, actor, mode in probe.schedule():
            model = "gpt-a" if actor == "original" else "gpt-b"
            name = stage + "_" + order
            current = self.jobs[model, mode + "_" + name]
            original = self.jobs[model, name]
            self.assertEqual(original["schema"], current["schema"])
            expected = original["prompt"]
            if mode == "specific":
                expected = expected.replace(probe.BEFORE, probe.AFTER)
            self.assertEqual(current["prompt"], expected)
            if stage == "reply":
                counterpart = records(current)["S01_1"]["相手の再検討"]
                self.assertEqual(counterpart["判定"], "未確定" if actor == "peer" else "支持")
        first = list(probe.schedule())[::2]
        self.assertEqual(sum(x[3] == "specific" for x in first), 6)

    def test_need_evidence_for_narrowing_and_unique_target(self):
        for patch in (dict(anchors=["資料に記載なし"]), dict(kind="other")):
            paper = deepcopy(self.paper)
            paper["rows"]["S01"]["notes"][0].update(patch)
            with self.assertRaises(ValueError):
                probe.alternatives(self.args[3], paper)
        with self.assertRaises(ValueError):
            probe.conduct(*self.args, 25, self.runner)
        changed = deepcopy(self.args[3])
        changed["S01_2"]["full"]["D1"] = "資料が変更された"
        with self.assertRaises(ValueError):
            probe.alternatives(changed, self.paper)

    def test_invalid_answer_stops_without_new_attempt(self):
        held, n = probe.conduct(*self.args, 24, lambda model, job: answer(model, "{}"))
        self.assertEqual((held["state"], n), ("held", 1))
        self.assertEqual(probe.conduct(*self.args, 24, self.runner), (held, 0))
