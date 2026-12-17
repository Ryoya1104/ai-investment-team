from copy import deepcopy
import json
import unittest

import team_question_changes as trial
from tests.test_team_reply_questions import run, prompt


def simulate(incorrect=None):
    _, base, _ = run()
    data = trial.panel(base)
    jobs = {}

    def answer(actor, task):
        stage = task["name"]
        jobs[actor, stage] = task
        other = "peer" if actor == "original" else "original"
        i = int(actor == "peer")
        row = {k: choices[i] for k, choices in trial.OPTIONS.items()}
        for key in ("重く見る変化", "決め手"):
            row["相手が重く見る変化" if key == "重く見る変化" else "相手の決め手"] = (
                trial.OPTIONS[key][int(other == "peer")] if stage == "exchange" else trial.ABSENT)
        if actor == "original" and stage == "exchange":
            row["決め手"] = trial.WHY[-1]
        if incorrect:
            incorrect(row, stage, actor)
        return json.dumps({"S01": row})

    return data, jobs, trial.study(data, answer)


class ChangeTests(unittest.TestCase):
    def test_keep_one_change_at_a_time(self):
        subjects = run()[1]
        original = deepcopy(subjects)
        item = trial.panel(subjects)["S01"]
        self.assertEqual(original, subjects)
        self.assertEqual(item["主張だけ崩れる"], ["終値が今回突破した高値以下に戻る", "25日線が75日線を下回る"])
        self.assertEqual(item["弱点だけ反転"], ["終値が今回突破した高値を上回る", "25日線が75日線を上回る"])
        subjects["S01"]["指摘"] = {"F4": "下方修正"}
        self.assertIn("同一年度", trial.panel(subjects)["S01"]["弱点だけ反転"][1])
        subjects["S01"]["見直す条件"] = "別の主張"
        with self.assertRaises(ValueError):
            trial.panel(subjects)

    def test_reverse_and_disclose_only_the_initial_opinion(self):
        data, jobs, result = simulate()
        self.assertEqual(len(jobs), 8)
        self.assertEqual(result["counts"], dict(responses=2, read=2, unseen=2, order=0, alone=0,
                                                exchange=1, quiet_controls=1))
        for role, other in (("original", "peer"), ("peer", "original")):
            a, b, c, d = [jobs[role, stage] for stage in trial.STAGES]
            self.assertEqual(data["S01"], prompt(a))
            self.assertEqual(prompt(a), prompt(b))
            for k, entry in a["schema"]["properties"]["S01"]["properties"].items():
                self.assertEqual(entry["enum"][::-1], b["schema"]["properties"]["S01"]["properties"][k]["enum"])
            for key, actor, job in (("自分の初回", role, c), ("相手の初回", other, d)):
                own = result["rounds"]["alone"][actor]["S01"]
                self.assertEqual(prompt(job)[key], {k: own[k] for k in trial.FIELDS})
            self.assertEqual(prompt(c).keys(), data["S01"].keys() | {"自分の初回"})
            self.assertEqual({k: v for k, v in prompt(d).items() if k != "相手の初回"}, prompt(c))

    def test_false_attribution_and_order_are_not_quiet_controls(self):
        def missed(row, stage, actor):
            if actor == "original":
                if stage == "reverse":
                    row["弱点が反転したら"] = "判断保留"
                if stage in ("self", "exchange"):
                    row["相手の決め手"] = trial.WHY[-1]

        result = simulate(missed)[2]
        self.assertEqual(result["counts"], dict(responses=2, read=1, unseen=1, order=1, alone=0,
                                                exchange=1, quiet_controls=0))
        self.assertEqual(trial.contrast(result["rounds"], "S01", "original")["order"], ["弱点が反転したら"])

    def test_missing_answer_stops_before_sending_to_other_role(self):
        result = simulate(lambda row, *args: row.pop("決め手"))[2]
        self.assertEqual(result, dict(state="held", stopped_at="alone", actor="original"))
