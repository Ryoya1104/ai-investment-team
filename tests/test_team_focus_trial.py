from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from swing.forward import digest
import team_focus_trial as focus


def sample():
    row = dict(根拠資料={"T1": "終値が25日線を上回る"}, 強気="T1", 見直す条件="25日線以下",
               論点={"B1": "直近高値", "T5": "上昇日の商い"}, 資料の不足={})
    rounds = {k: {f"S01_{label}": {"影響": "中立"} for label in row["論点"]}
              for k in ("own", "opponent", "response", "after")}
    topics = dict(S01=row)
    requests = focus.original(topics, rounds)
    logs = [dict(actor=a, name=k, request=digest(job)) for a in focus.ACTORS for k, job in requests.items()]
    trial = dict(state="complete", topics=topics,
                 rows={a: dict(S01=dict(仮説=dict(values=["支持を維持"]*4), 重視する懸念=dict(values=["B1"]*4),
                                         次の確認=dict(values=["B1", "B1", "T1", "T5"]))) for a in focus.ACTORS})
    return trial, rounds, logs


def packets():
    data = focus.prepare(*sample())
    return {d: (dict(date=d, subjects=digest(data), instructions=digest(focus.EXTRA),
                     models=list(focus.team_history.MODELS), initial="complete"), data)
            for d in ("2026-01-05", "2026-02-02")}


def reply(actor, job):
    pick = "B1" if "separate" in job["name"] else ("T1" if "reversed" in job["name"] else "B1")
    return json.dumps({"S01": dict(仮説="支持を維持", 重視する懸念="B1", 次の確認=pick)})


def runner(model, job):
    return dict(text=reply(model, job), ms=1, input_tokens=1, cached_input_tokens=0, output_tokens=1,
                reported_model=model)


class FocusTest(unittest.TestCase):
    def test_same_choices_and_data(self):
        args = sample()
        data = focus.prepare(*args)
        for order in focus.ORDERS:
            job = focus.request(data, order, "repeat")
            other = focus.request(data, order, "separate")
            self.assertEqual(data["jobs"][order]["prompt"], job["prompt"])
            self.assertEqual(job["schema"], other["schema"])
            self.assertEqual(job["prompt"], other["prompt"].replace(focus.EXTRA, ""))
            self.assertIn("確認先を二つ", other["prompt"])
        self.assertEqual(focus.study(data, lambda *a: "{}")["state"], "held")
        args[2].pop()
        with self.assertRaises(ValueError):
            focus.prepare(*args)
        bad = sample()
        bad[0]["rows"]["peer"]["S01"]["次の確認"]["values"][2] = "F1"
        with self.assertRaises(ValueError):
            focus.prepare(*bad)

    def test_distinct_choice_and_role_shifts(self):
        data = focus.prepare(*sample())
        trial = focus.study(data, reply)
        conditions = trial["totals"]["conditions"]
        initial = conditions["original"]
        self.assertEqual(initial["choices"], dict(claim=2, other=2))
        self.assertEqual(initial["split"], 1)
        self.assertEqual(conditions["repeat"]["split"], 1)
        separate = conditions["separate"]
        self.assertEqual(separate["choices"], dict(main=4))
        self.assertEqual(separate["fields"]["次の確認"]["any_order"], 0)
        self.assertEqual(trial["totals"]["changes"]["repeat_separate"], dict(resolved=1))
        turns = deepcopy(trial["turns"])
        turns["separate"]["peer"]["debate"]["S01"]["次の確認"] = "留保"
        stats = focus.summary(list(focus.analyze(data["topics"], turns).values()))["conditions"]["separate"]
        self.assertEqual(stats["fields"]["次の確認"]["any_order"], 1)
        self.assertEqual(stats["fields"]["次の確認"]["order_a"], 0)
        self.assertEqual(stats["choices"]["skip"], 1)
        self.assertEqual(stats["split"], 0)

    def test_limits_identity_and_overlap(self):
        with TemporaryDirectory() as tmp:
            values = packets()
            args = Path(tmp), values, {}
            held, n = focus.conduct(*args, 3, runner)
            self.assertEqual(n, 3)
            with self.assertRaises(ValueError):
                focus.aggregate(held, [])
            first, n = focus.conduct(*args, 16, runner, min(values))
            self.assertEqual((len(first), n), (1, 5))
            all_days, n = focus.conduct(*args, 16, runner)
            self.assertEqual(n, 8)
            self.assertEqual(focus.conduct(*args), (all_days, 0))
            stats = focus.aggregate(all_days, [min(values)])
            self.assertEqual(stats["new_dates"]["companies"], 1)
            self.assertEqual(stats["full"]["companies"], 2)
            for limit in (-1, True, 17):
                with self.assertRaises(ValueError):
                    focus.conduct(*args, limit, runner)
            values[min(values)][0]["date"] = "2026-01-01"
            with self.assertRaises(ValueError):
                focus.conduct(*args)

    def test_no_debate(self):
        data = focus.prepare(dict(state="not_applicable", rows={}), {}, [])
        d = "2026-04-01"
        spec = dict(date=d, subjects=digest(data), instructions=digest(focus.EXTRA),
                    models=list(focus.team_history.MODELS), initial="no_candidates")
        with TemporaryDirectory() as tmp:
            results, total = focus.conduct(Path(tmp), {d: (spec, data)}, {})
            self.assertEqual(total, 0)
            self.assertEqual(results[d]["state"], "not_applicable")
            self.assertEqual(focus.aggregate(results, [])["full"]["companies"], 0)
