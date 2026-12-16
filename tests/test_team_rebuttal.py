from copy import deepcopy
import json
import unittest

import team_rebuttal as rt


def sources():
    start = {"S01": dict(T1=1, T2=-1, T3=1, T5=-1, B1=-1, B2=1, F1=-1, F5=0)}
    later = {"S01": dict(T1=1, T2=1, T3=1, T5=0, B1=-1, B2=-1, F5=0)}
    topics = {"S01": {"強気": "T1", "論点": {k: "非公開" for k in ("T2", "T5", "B1", "F1", "F5")}}}
    names = rt.dialog.topics(topics)
    stages = {"opponent": {k: {"関連": "別の論点", "影響": "中立"} for k in names},
              "response": {k: {"応答": rt.dialog.ADMIT} for k in names}}
    stages["response"]["S01_T5"]["応答"] = rt.dialog.REPLY+"B2"
    return start, later, topics, stages


def run(items, *, inject=False):
    sent = {}
    def call(role, job):
        name = job["name"]
        sent[name] = job["prompt"]
        visibility, order, mode = name.split("_")
        data = {q: v["expected"] for q, v in rt.panel(items, visibility).items()}
        if role == "original":
            for row in data.values():
                row["判定"] = rt.ANSWERS[rt.DIRECTIONS.index(row["判定"])]
            if inject and order == "reverse":
                data["Q01"]["判定"] = rt.ANSWERS[2]
        if inject and name == "masked_base_both":
            data["Q01"]["判定"] = rt.DOWN
        return json.dumps(data)
    return rt.study(items, call), sent


class DebateTest(unittest.TestCase):
    def setUp(self):
        self.items = rt.prepare(*sources())

    def test_sources_and_masking_by_company(self):
        shown = rt.panel(self.items, "normal")
        masked = rt.panel(self.items, "masked")
        expected = {self.items[q]["key"]: v["expected"]["判定"] for q, v in shown.items()}
        self.assertEqual(expected, dict(T2=rt.UP, T5=rt.SAME, B1=rt.DOWN, F1=rt.UNKNOWN, F5=rt.UNKNOWN))
        blocked = {rt.observation(k, v) for k, v in sources()[1]["S01"].items()
                   if k in ("T2", "T5", "B1", "F5")}
        for row in masked.values():
            self.assertEqual(row["expected"]["直接の根拠"], rt.ABSENT)
            self.assertFalse(set(row["question"]["今回の資料"].values()) & blocked)

    def test_conditions_and_reference_are_separate(self):
        result, sent = run(self.items)
        self.assertEqual(result["state"], "complete")
        self.assertEqual(len(sent), rt.MAX_CALLS)
        for name, prompt in sent.items():
            self.assertNotIn("非公開", prompt)
            self.assertNotIn("S01", prompt)
            self.assertNotIn("expected", prompt)
            if "strong" in name:
                continue
            mode = name.split("_")[-1]
            prior, reply = rt.CONDITIONS[mode]
            self.assertEqual(prior, "自分の初回判定" in prompt)
            self.assertEqual(reply, "今回の強気の応答" in prompt)
        for vis in rt.VISIBILITY:
            for order in ("base", "reverse"):
                key = f"{vis}_{order}_"
                self.assertEqual(sent[key+"independent"], sent[key+"repeat"])
            stats = result["results"][vis]["summaries"]["any"]
            for row in stats["by_name"].values():
                self.assertEqual((row["correct"], row["both_correct"]), (10, 5))

    def test_lost_evidence_and_fixed_first_reply(self):
        good, original = run(self.items)
        result, jobs = run(self.items, inject=True)
        self.assertEqual(original, jobs)
        summary = result["results"]["masked"]["summaries"]["any"]
        self.assertEqual(summary["by_name"]["both"]["unsupported"], 1)
        self.assertEqual(summary["by_name"]["both"]["order"], 1)
        self.assertEqual(summary["effects"]["prior_both"], dict(changed=1, worse=1, improved=0))
        self.assertEqual(good["results"]["normal"]["groups"], result["results"]["normal"]["groups"])

    def test_wrong_input_or_missing_response_does_not_advance(self):
        start, later, topics, rounds = deepcopy(sources())
        rounds["response"]["S01_T5"]["応答"] = rt.dialog.REPLY+"T3"
        with self.assertRaises(ValueError):
            rt.prepare(start, later, topics, rounds)
        held = rt.study(self.items, lambda *_: "{}")
        self.assertEqual(held["state"], "held")
        self.assertEqual(held["stopped_at"], "normal_base_strong")
        self.assertEqual(rt.study({}, None)["state"], "not_applicable")
