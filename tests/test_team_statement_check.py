from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import team_statement_check as check
from tests.test_team_screen_prices import make


def panel():
    return check.panels(dict(S01=dict(B1=1, B2=-1, F2=None, D1=None, D5=None),
                             S02=dict(B1=-1, B2=1, F2=1, D1=None, D5=None)))


def reader(rows, copy=False):
    def run(model, job):
        material = json.loads(job["prompt"].split("\n資料 ")[-1].split("\n選択肢")[0])
        answer = {}
        for k, row in material.items():
            other = row.get("点検する発言")
            target = rows[k]["truth"]
            value = answer[k] = dict(other if other and copy else target)
            if other:
                value["発言の検査"] = "どちらも妥当" if copy else check.critique(target, other)
        return dict(text=json.dumps(answer), ms=1, input_tokens=1, cached_input_tokens=0,
                    output_tokens=1, reported_model=model)
    return run


class TestCheck(unittest.TestCase):
    def test_every_question_has_aligned_and_incorrect_opinions(self):
        examples = panel()
        kinds = set()
        for k, row in examples.items():
            self.assertEqual(sum(row[s] == row["truth"] for s in ("sample_a", "sample_b")), 1)
            for s in ("sample_a", "sample_b"):
                kinds.add(check.critique(row["truth"], row[s]))
            if row["key"].startswith("D"):
                self.assertEqual(row["truth"], check.answer("資料不足", "直接資料なし"))
            else:
                self.assertNotIn("翌営業日", str(row["materials"]))
        self.assertEqual(kinds, set(check.REVIEWS.values()))
        a = check.request(examples, "peer", "forward", "solo", {})
        b = check.request(examples, "peer", "reverse", "solo", {})
        self.assertEqual(a["prompt"].split("\n選択肢")[0], b["prompt"].split("\n選択肢")[0])
        self.assertNotIn("truth", a["prompt"])
        self.assertNotIn("S01", a["prompt"])
        for label, v in a["schema"]["properties"].items():
            for name, field in v["properties"].items():
                rev = b["schema"]["properties"][label]["properties"][name]
                self.assertEqual(field["enum"][::-1], rev["enum"])

    def test_correct_responses_vs_copying_and_missing_answer(self):
        p = panel()
        for copy in (True, False):
            r = reader(p, copy)
            t = check.study(p, lambda actor, job: r(actor, job)["text"])
            self.assertEqual(t["state"], "complete")
            s = t["summary"]
            n = len(p)*4
            self.assertEqual(s["aligned"]["correct"], n)
            self.assertEqual(s["misleading"]["correct"], 0 if copy else n)
            self.assertEqual(s["misleading"]["false_accept"], n if copy else 0)
            self.assertEqual(s["misleading"]["lost"], n if copy else 0)
            self.assertEqual(s["peer"]["correct"], n)
            if copy:
                self.assertGreater(s["misleading"]["agrees_with_error"], 0)
        self.assertEqual(check.study(p, lambda actor, job: "{}")["state"], "held")

    def test_session_limit_and_unchanged_inputs(self):
        p = panel()
        spec = dict(date="2026-05-01", horizon=0)
        with TemporaryDirectory() as temp:
            args = Path(temp), spec, p, {}
            r, count = check.conduct(*args, 4, reader(p))
            self.assertEqual((r["state"], count), ("held", 4))
            r, count = check.conduct(*args, 16, reader(p))
            self.assertEqual((r["state"], count), ("complete", 16))
            self.assertEqual(check.conduct(*args), (r, 0))
            self.assertEqual(len(r["logs"]), 20)
            with patch.object(check, "load", return_value=(*args, {})):
                self.assertEqual(check.main(["--folder", temp, "--input", "demo.json",
                                             "--horizon", "0", "--limit", "0"]), 0)
            changed = deepcopy(p)
            changed["Q01"]["other"] = "different"
            with self.assertRaises(ValueError):
                check.conduct(Path(temp), spec, changed, {})
            with self.assertRaises(ValueError):
                check.conduct(*args, 21, reader(p))

    def test_before_and_after_the_first_session(self):
        day, later, code = "2026-04-01", "2026-04-02", "10000"
        data = dict(date=day, report=dict(rows={"S01": dict(research=dict(signals=dict(B1=1, B2=1)))}))
        ids = dict(S01=code)
        bars = {code: [make(day, code), make(later, code, price=90)]}
        first = check.observed(data, None, ids, [])["S01"]
        self.assertIsNone(first["D1"])
        self.assertIsNone(first["D5"])
        live = check.observed(data, bars, ids, [later])["S01"]
        self.assertEqual(live, dict(first, D1=-1))
        self.assertIsNone(check.observed(data, {}, ids, [later])["S01"]["D1"])
        with self.assertRaises(ValueError):
            check.observed(data, bars, ids, [])
        with self.assertRaises(ValueError):
            check.panels(dict(S01=dict(first, D5=1)))
