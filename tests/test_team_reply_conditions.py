from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from swing.forward import digest
import team_reply_conditions as study


def packet():
    case = dict(signs=dict(B1=1, T2=-1, T3=1), include_flat=True)
    evidence = {k: study.ex.observation(case, k) for k in case["signs"]}
    group = dict(強気="B1", 論点={"T2": "確認"}, 根拠資料=evidence)
    topic = "S01_T2"
    result = dict(topics={"S01": group}, rounds={"response": {topic: {"応答": "限定的・T3"}}})
    panel, _ = study.prepare({"S01": case}, result)
    return panel


def correct(panel, request):
    data = {}
    for label, value in request["schema"]["properties"].items():
        row = data[label] = {k: x["enum"][0] for k, x in value["properties"].items()}
        if "指摘の引用" in row:
            item = panel[label]
            row.update(指摘の引用=item["ids"]["T2"], 支えの引用=item["ids"]["T3"])
    return json.dumps(data, ensure_ascii=False)


class ConditionsTest(unittest.TestCase):
    def test_treatment_uses_the_other_roles_question(self):
        panel = packet()
        logs = {}

        def call(actor, job):
            logs[actor, job["name"]] = job["prompt"]
            text = correct(panel, job)
            if actor == "peer" and job["name"].endswith("_challenge"):
                return text.replace(study.TEST[0], study.TEST[1])
            return text

        result = study.study(panel, call)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(len(logs), study.LIMIT)
        for order in study.ORDERS:
            def given(stage):
                prompt = logs["original", order+"_"+stage]
                self.assertNotIn("優先", prompt)
                return json.loads(prompt.splitlines()[1].removeprefix("資料 "))["S01_T2"]
            entry = given("answer")
            rounds = result["rounds"][order]
            self.assertEqual(entry.pop("相手からの質問"), rounds["challenge"]["peer"]["S01_T2"])
            self.assertEqual(entry.pop("相手の初回"), rounds["solo"]["peer"]["S01_T2"])
            self.assertEqual(entry, given("control"))
            entry.pop("自分の初回")
            self.assertEqual(entry, given("solo"))
            expected = list(study.SCENES)
            self.assertEqual(list(entry["今後の仮定"]), expected if order == "forward" else expected[::-1])

    def test_invalid_cite_cannot_reach_other_role(self):
        panel = packet()
        calls = []

        def broken(actor, job):
            calls.append(actor)
            return correct(panel, job).replace('"指摘の引用": "'+panel["S01_T2"]["ids"]["T2"]+'"',
                                               '"指摘の引用": "資料なし"')
        result = study.study(panel, broken)
        self.assertEqual((result["state"], calls, result["issues"]), ("held", ["original"], ["S01_T2"]))
        self.assertEqual(study.prepare({}, dict(topics={})), ({}, {}))

    def test_resume_limit_and_replay(self):
        panel = packet()

        def run(model, job):
            return dict(text=correct(panel, job), reported_model=model, input_tokens=3, cached_input_tokens=1,
                        output_tokens=2, ms=10)

        with TemporaryDirectory() as tmp:
            spec = dict(date="2025-04-01", subjects=digest(panel), initial="complete",
                        instructions=digest(study.GUIDE), models=list(study.debate.MODELS))
            bundle = (Path(tmp), {}, spec, panel)
            before, n = study.evaluate(bundle, 5, run)
            self.assertEqual((before["state"], n), ("held", 5))
            result, n = study.evaluate(bundle, 11, run)
            self.assertEqual((result["state"], n, len(result["logs"])), ("complete", 11, 16))
            self.assertEqual(study.evaluate(bundle), (result, 0))
            panel.clear()
            with self.assertRaises(ValueError):
                study.evaluate(bundle, 1, run)
