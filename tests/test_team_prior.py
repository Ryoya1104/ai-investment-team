import json
import unittest
from unittest.mock import patch

import team_dialogue as dialogue
import team_peer as peer
import team_prior as prior
from tests.test_team_peer import PeerFixture


def respond(job, flag=None):
    data = {}
    for topic, spec in job["schema"]["properties"].items():
        options = spec["properties"]
        answer = {k: values["enum"][-1] for k, values in options.items()}
        if "業績への寄与" in answer:
            answer["業績への寄与"] = flag or "資料不足"
        data[topic] = answer
    return json.dumps(data)


class PriorTest(PeerFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.args = self.root, self.plan, self.cases, self.base, {}, "second-model"
        peer.evaluate(*self.args, 6, self.invoke)
        self.jobs = []

        def runner(model, job):
            return self.wrap(respond(job))

        self.initial, _ = dialogue.evaluate(*self.args, 5, runner)

    def run_job(self, model, job):
        self.assertEqual(model, "second-model")
        self.jobs.append(job)
        return self.wrap(respond(job))

    def test_only_prior_and_response_toggle_and_replay(self):
        part, added = prior.evaluate(*self.args, 3, self.run_job)
        self.assertEqual((part["state"], added), ("held", 3))
        full, added = prior.evaluate(*self.args, 5, self.run_job)
        self.assertEqual((full["state"], added), ("complete", 5))
        self.assertEqual(len(self.jobs), 8)
        expected = ["neither", "prior", "reply", "both"]
        self.assertEqual([job["name"] for job in self.jobs], expected + [k + "_reverse" for k in expected[::-1]])
        base = None
        for job in self.jobs:
            lead, rest = job["prompt"].split("\n資料 ")
            body = json.loads(rest.split("\n")[0])
            name = job["name"].removesuffix("_reverse")
            prior_flag, reply_flag = prior.CONDITIONS[name]
            self.assertEqual(prior_flag, "自分の初回判定" in body)
            self.assertEqual(reply_flag, "強気側からの応答" in body)
            if prior_flag:
                self.assertEqual(body.pop("自分の初回判定"), self.initial["rounds"]["opponent"])
            if reply_flag:
                self.assertEqual(body.pop("強気側からの応答"), self.initial["rounds"]["response"])
            self.assertNotIn("変更せず", lead)
            self.assertEqual(list(body), ["対象"])
            if base is None:
                base = lead, body
            self.assertEqual((lead, body), base)
        for a, b in zip(self.jobs[:4], reversed(self.jobs[4:])):
            forward, reverse = [job["schema"]["properties"] for job in (a, b)]
            for topic, spec in forward.items():
                for k, choices in spec["properties"].items():
                    self.assertEqual(choices["enum"][::-1], reverse[topic]["properties"][k]["enum"])
        self.assertEqual(set(full["rows"]), set(self.initial["differences"]))
        self.assertEqual(dialogue.evaluate(*self.args), (self.initial, 0))
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(prior.evaluate(*self.args), (full, 0))
        path = self.root / "prior" / "calls" / "reply" / (self.plan["date"] + ".json")
        path.unlink()
        with self.assertRaises(ValueError):
            prior.evaluate(*self.args, 8, self.run_job)
        self.assertEqual(len(self.jobs), 8)

    def test_direction_of_change_and_instability(self):
        a, b, c = "中立", "裏付け不足", "影響不明"
        def change(left, right):
            return prior.classify(a, [left, left], [right, right])
        self.assertEqual(change(b, b), "unchanged")
        self.assertEqual(change(a, b), "from_initial")
        self.assertEqual(change(b, a), "to_initial")
        self.assertEqual(change(b, c), "other_change")
        self.assertEqual(prior.classify(a, [a, b], [c, c]), "varied")
        self.assertEqual(prior.classify(a, [b, b], [a, c]), "varied")
        choices = dict(neither=b, prior=a, reply=c, both=b)
        init = dict(x=dict(影響=a, 関連="別の論点"))
        answers = {k + s: dict(x=dict(影響=v, 関連="別の論点"))
                   for k, v in choices.items() for s in ("", "_reverse")}
        result = prior.analyze(init, answers)
        self.assertEqual(result["x"]["影響"]["effects"],
                         dict(add_prior="to_initial", add_prior_with_reply="other_change",
                              add_reply="other_change", add_reply_with_prior="from_initial"))
        counts = prior.totals(result)
        self.assertEqual(counts["影響"]["add_prior"]["to_initial"], 1)
        self.assertEqual(counts["関連"]["add_reply"]["unchanged"], 1)

    def test_incomplete_cannot_be_an_unchanged_decision(self):
        records = {"S01": {"論点": {"F5": "注記"}}}
        previous = dict(state="complete", rounds=dict(opponent={"S01_F5": {}}, response={"S01_F5": {}}))
        for output in ("{}", None):
            def invalid(job):
                return respond(job, "増益に寄与") if output is None else output
            result = prior.study(records, previous, invalid)
            self.assertEqual((result["state"], result["stopped_at"]), ("held", "neither"))
            self.assertNotIn("rows", result)
        self.assertEqual(prior.study({}, dict(state="not_applicable"), self.fail)["state"], "not_applicable")
        previous["rounds"]["opponent"].clear()
        with self.assertRaises(ValueError):
            prior.study(records, previous, self.fail)

class HistoricalTest(unittest.TestCase):
    def test_frozen_initial_only_all_days_and_correct_model(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tests.test_team_exchange import Script
        from tests.test_team_history_trial import source
        import team_history as history
        import team_history_trial as trial
        import team_history_prior as study

        script = Script()
        raw = source()
        dates = list(raw["packets"])
        asked = []
        settings = {"cli": "example"}

        def first(model, job):
            return dict(text=script(job), ms=2, reported_model=model,
                        input_tokens=1, output_tokens=1, cached_input_tokens=0)

        def run(model, job):
            self.assertEqual(model, history.MODELS[1])
            asked.append(job)
            for word in ["90120", "NEVER_SEND", *dates]:
                self.assertNotIn(word, job["prompt"])
            return dict(text=respond(job), ms=2, reported_model=model,
                        input_tokens=1, output_tokens=1, cached_input_tokens=0)

        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with self.assertRaises(ValueError):
                study.evaluate(folder, raw, settings, 1, run)
            self.assertFalse(asked)
            trial.conduct(folder, raw, settings, 154, first)
            trial.conduct(folder, raw, seal=True)
            with self.assertRaises(ValueError):
                study.evaluate(folder, raw, {"cli": "other"}, 1, run)
            with self.assertRaises(ValueError):
                study.evaluate(folder, raw, settings, 57, run)
            stage, n = study.evaluate(folder, raw, settings, 1, run)
            self.assertEqual((n, len(stage), stage[dates[0]]["state"]), (1, 1, "held"))
            stage, n = study.evaluate(folder, raw, settings, 55, run)
            self.assertEqual((n, len(stage), len(asked)), (47, 7, 48))
            self.assertEqual(stage[dates[2]]["state"], "not_applicable")
            combined = study.combined(stage)
            self.assertEqual(len(combined), sum(len(d["rows"]) for d in stage.values()))
            self.assertGreater(len(combined), 0)
            with patch("subprocess.run", side_effect=AssertionError):
                self.assertEqual(study.evaluate(folder, raw), (stage, 0))
