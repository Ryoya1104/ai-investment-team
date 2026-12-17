import json
import unittest

from swing.forward import digest
import team_support_trial as study
from tests.test_team_support_check import sample, rising


def fixture():
    bars, case = rising()
    material, result = sample(case)
    rounds = result["rounds"]
    rounds["response"]["S01_T3"] = {"応答": study.talk.ADMIT}
    for name in ("own", "opponent", "control", "after"):
        for v in rounds[name].values():
            v["関連"] = "補助材料"
    rows = dict(companies={"S01": dict(high=True)},
                items=[dict(label="S01", stage="dialogue", kind="implied", left="T2")])
    temp = dict(material, eligible={}, duplicates=[])
    jobs = [study.strong(temp, "response"), study.weak(temp, "after", {})]
    logs = [dict(name=v["name"], actor=a, status="completed", request=digest(v))
            for v, a in zip(jobs, ("original", "peer"))]
    return material, result, rows, logs


def simulated(actor, job):
    props = job["schema"]["properties"]
    if actor == "original":
        return json.dumps({k: dict(応答=study.DUPLICATE if job["name"] == "response" else study.talk.ADMIT)
                           for k in props})
    return json.dumps({k: dict(関連="補助材料", 影響="裏付け不足" if job["name"] == "after" else "仮説を弱める")
                       for k in props})


class StudyTests(unittest.TestCase):
    def test_only_affected_answer_changed(self):
        inputs = fixture()
        source = digest(inputs)
        data = study.subject(*inputs)
        self.assertEqual(set(data["eligible"]), {"S01_T2", "S01_T3"})
        self.assertEqual(data["duplicates"], ["S01_T2"])
        self.assertEqual(study.required({"d": (None, data)}), 7)
        jobs = {}

        def collect(actor, job):
            jobs[job["name"]] = job
            return simulated(actor, job)
        test = study.study(data, collect)
        self.assertEqual(test["state"], "complete")
        self.assertEqual(set(jobs), set(study.STAGES+study.REVIEW))
        self.assertEqual(digest(inputs), source)
        self.assertEqual(digest(jobs["response"]), inputs[3][0]["request"])
        self.assertEqual(digest(jobs["after"]), inputs[3][1]["request"])
        self.assertEqual(jobs["guided"]["prompt"].replace(study.NOTE, ""), jobs["response"]["prompt"])
        self.assertEqual(jobs["guided"]["schema"], jobs["response"]["schema"])
        for key in data["eligible"]:
            def choices(stage):
                return jobs[stage]["schema"]["properties"][key]["properties"]["応答"]["enum"]
            self.assertEqual([v for v in choices("guided") if v != study.DUPLICATE], choices("filtered"))
            self.assertEqual(choices("filtered")[::-1], choices("reverse"))
        before, revised = [json.loads(jobs[k]["prompt"].splitlines()[1][3:]) for k in ("after", "revised")]
        before["強気側からの応答"]["S01_T2"]["応答"] = study.talk.ADMIT
        self.assertEqual(before, revised)
        self.assertFalse(test["rows"]["S01_T3"]["peer"])
        metrics = study.summarize({"a": (None, data)}, {"a": dict(test, logs=[{}]*7)})
        self.assertEqual((metrics["eligible"], metrics["twice"], metrics["peer_changed"]), (2, 1, 1))

    def test_no_misstatement_weak_does_not_repeat(self):
        material, result, saved, logs = fixture()
        result["rounds"]["response"]["S01_T2"] = {"応答": study.talk.ADMIT}
        saved["items"] = []
        logs[1]["request"] = digest(study.weak(material, "after", {}))
        data = study.subject(material, result, saved, logs)
        self.assertEqual(study.required({"day": (None, data)}), 4)
        result = study.study(data, simulated)
        self.assertEqual((result["state"], result["reviews"]), ("complete", {}))

    def test_stale_and_wrong_choices(self):
        items = fixture()
        data = study.subject(*items)
        test = study.study(data, lambda actor, job: simulated(actor, dict(job, name="response")))
        self.assertEqual(test, dict(state="held", stopped_at="filtered"))
        items[3][0]["request"] = "invalid"
        with self.assertRaises(ValueError):
            study.subject(*items)
        changed = fixture()
        changed[2]["items"] = []
        with self.assertRaises(ValueError):
            study.subject(*changed)
        self.assertEqual(study.subject({}, {}, {}, []), {})

    def test_uncertain_effect(self):
        def answer(a, b, c, d):
            return {x: dict(影響=y) for x, y in zip(("initial", *study.REVIEW), (a, b, c, d))}
        self.assertEqual(study.effect(answer(1, 0, 0, 0)), "repeat_changed")
        self.assertEqual(study.effect(answer(1, 1, 1, 0)), "correction_varied")
        self.assertEqual(study.effect(answer(1, 1, 1, 1)), "same")
