from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from swing.forward import digest
import team_pair_reasons as trial
from tests.test_team_reply_conditions import packet, correct


def answer(panel, request):
    data = json.loads(correct(panel, request))
    for value in data.values():
        if "継続の観測" in value:
            for k, signs in trial.base.SCENES.items():
                value[k+"の観測"] = trial.SIGN[signs]
                value[k+"の評価"] = "判定困難・持続が不明"
    return json.dumps(data, ensure_ascii=False)


class ReasonsTest(unittest.TestCase):
    def test_same_sources_and_references(self):
        panel = packet()
        for actor in trial.base.ACTORS:
            for order in trial.base.ORDERS:
                source = trial.base.job(panel, actor, order, "solo", {})
                for stage in ("repeat", "defined", "separate"):
                    job = trial.job(panel, actor, order, stage, {})
                    self.assertEqual(source["prompt"].splitlines()[1], job["prompt"].splitlines()[1])
                    if stage == "separate":
                        continue
                    same = dict(job, name=source["name"])
                    if stage == "defined":
                        self.assertIn(trial.MEANING, same["prompt"])
                        same["prompt"] = same["prompt"].replace(trial.MEANING, "")
                    self.assertEqual(source, same)

    def test_misread_or_wrong_reason_halts_exchange(self):
        panel = packet()
        for field, value in (("継続の観測", "どちらも上"), ("継続の評価", "補強・指摘側の改善を重視"),
                             ("継続の評価", "弱める・支え側の弱さを重視")):
            attempted = []

            def run(actor, request):
                attempted.append(request["name"])
                data = json.loads(answer(panel, request))
                if request["name"] == "forward_separate":
                    data["S01_T2"][field] = value
                return json.dumps(data)
            result = trial.study(panel, run)
            self.assertEqual(result["state"], "held")
            self.assertEqual(result["issues"], ["S01_T2"])
            self.assertEqual(attempted[-1], "forward_separate")
            self.assertNotIn("forward_exchange", attempted)

    def test_exchange_uses_only_verified_separate_answers_and_replays(self):
        panel = packet()
        calls = {}

        def run(model, job):
            data = json.loads(job["prompt"].splitlines()[1].removeprefix("資料 "))
            calls[model, job["name"]] = data["S01_T2"]
            return dict(text=answer(panel, job), reported_model=model, input_tokens=3,
                        cached_input_tokens=1, output_tokens=2, ms=10)

        with TemporaryDirectory() as tmp:
            prior = {"baseline": "ok"}
            spec = dict(date="2025-04-01", initial="complete", subjects=digest(panel), prior=digest(prior),
                        instructions=digest(trial.GUIDE), models=list(trial.base.debate.MODELS))
            bundle = (Path(tmp), {}, spec, panel, prior)
            self.assertEqual(trial.evaluate(bundle, 3, run)[1], 3)
            result, n = trial.evaluate(bundle, 17, run)
            self.assertEqual((result["state"], n, len(calls)), ("complete", 17, 20))
            self.assertEqual(trial.evaluate(bundle), (result, 0))
            for order in trial.base.ORDERS:
                for model, role in zip(spec["models"], trial.base.ACTORS, strict=True):
                    question = calls[model, order+"_exchange"].copy()
                    expected = result["rounds"][order]["separate"][trial.base.other(role)]["S01_T2"]
                    self.assertEqual(question.pop("相手の判断"), expected)
                    self.assertEqual(question, calls[model, order+"_self"])
            prior["baseline"] = "change"
            with self.assertRaises(ValueError):
                trial.evaluate(bundle)
