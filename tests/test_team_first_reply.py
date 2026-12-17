from copy import deepcopy
import unittest

from swing.forward import digest
import team_first_reply as study
from tests.test_team_support_trial import fixture


def match():
    material, result, proof, _ = fixture()
    case = material["cases"]["S01"]
    case.update(missing={}, gate="passed")
    proof["companies"]["S01"].update(name="試験会社", code="12340")
    proof["items"][0]["right"] = "T1"
    proof["items"].append(dict(label="S01", stage="initial", kind="implied", left="T2", right="T1"))
    return material, result, proof


def inspect(material, result, proof):
    job, _ = study.recreate(material["cases"], material["team"])
    logs = [dict(name="reply", status="completed", request=digest(job))] if job else []
    return study.inspect_day(material, result, proof, logs)


class FirstReplyTests(unittest.TestCase):
    def test_both_stages_and_not_the_second_topic(self):
        data = match()
        before = digest(data)
        daily = inspect(*data)
        self.assertEqual(before, digest(data))
        row = daily["rows"]["S01"]
        self.assertEqual(row["focus"], "T2")
        self.assertEqual(row["support"], row["alternative"])
        self.assertEqual(row["peer"]["after"]["影響"], "裏付け不足")
        counts = study.counts({"d": daily, "n": {}})
        for key in ("both", "eligible", "duplicate", "later_duplicate", "both_duplicate", "same"):
            self.assertEqual(counts[key], 1)

    def test_one_side_only(self):
        inputs = match()
        material, result, proof = inputs
        result["rounds"]["response"]["S01_T2"] = {"応答": study.talk.ADMIT}
        proof["items"].pop(0)
        counts = study.counts({"d": inspect(*inputs)})
        self.assertEqual(counts["initial_only"], 1)
        self.assertEqual(counts["both_duplicate"], 0)
        material, result, proof = match()
        material["team"]["S01"]["再応答"].update(応答="未解決", 追加根拠="留保")
        proof["items"].pop()
        values = study.counts({"d": inspect(material, result, proof)})
        self.assertEqual(values["dialogue_only"], 1)
        self.assertEqual(values["later_duplicate"], 1)

    def test_no_hypothesis_or_deferred(self):
        material, result, proof = match()
        item = material["team"]["S01"]
        del item["再応答"]
        item["弱気"]["主な反証"] = "留保"
        proof["items"].pop()
        self.assertEqual(inspect(material, result, proof)["rows"]["S01"]["status"], "deferred")
        del item["弱気"]
        item["強気"] = "留保"
        proof["items"].clear()
        self.assertEqual(inspect(material, result, proof)["rows"]["S01"]["status"], "no_claim")

    def test_wrong_company_or_weakness(self):
        material, result, proof = match()
        with self.assertRaises(ValueError):
            study.inspect_day(material, result, proof, [])
        for change in (lambda m, r, p: p["items"].pop(),
                       lambda m, r, p: p["companies"]["S01"].update(high=None),
                       lambda m, r, p: p["companies"].clear(),
                       lambda m, r, p: m["team"]["S01"]["再応答"].update(応答対象="T3"),
                       lambda m, r, p: m["team"]["S01"]["再応答"].update(追加根拠="T3"),
                       lambda m, r, p: r["topics"]["S01"]["論点"].pop("T2")):
            data = deepcopy((material, result, proof))
            change(*data)
            with self.assertRaises(ValueError):
                inspect(*data)
