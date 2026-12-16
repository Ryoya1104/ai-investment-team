import json
import unittest

from team_exchange import (AGREE, APPRAISE, FOCUS, SKIP, ITEMS, ROLES, challenge, parsed, public_cases,
                           review, stability)
from team_examples import fictional


class Script:
    def __init__(self, changes=None):
        self.jobs = {}
        self.changes = changes or {}

    def __call__(self, request):
        name = request["name"]
        self.jobs[name] = request
        reply = {}
        for label, fields in request["schema"]["properties"].items():
            if label == "優先":
                reply[label] = SKIP
                continue
            options = {k: v["enum"] for k, v in fields["properties"].items()}
            row = {k: v[0] for k, v in options.items()}
            if name in ROLES and name != "news":
                row["見方"] = AGREE[-1]
            if name in ("lead", "single"):
                row["評価"] = APPRAISE[-1]
            if name == "reply":
                row.update(応答="未解決", 追加根拠=SKIP)
            if name in ("bear", "bear_reversed"):
                row[FOCUS] = next((key for key in (row["日足"], row["決算"]) if key != SKIP), SKIP)
            reply[label] = row
        if name in self.changes:
            return self.changes[name](reply)
        return json.dumps(reply, ensure_ascii=False)


class ExchangeTest(unittest.TestCase):
    def setUp(self):
        self.raw = fictional()
        self.cases = public_cases(self.raw)

    def test_workflow_and_isolation(self):
        script = Script()
        result = review(self.cases, script, probe=True)
        self.assertTrue(result["complete"])
        self.assertEqual(set(script.jobs), {*ROLES, "bull", "bear", "reply", "risk", "lead", "single",
                                            "flat", "bear_reversed", "flat_reversed"})
        self.assertNotIn("営業利益", script.jobs["trend"]["prompt"])
        self.assertNotIn("S04", script.jobs["fundamental"]["prompt"])
        self.assertNotIn("再応答", script.jobs["single"]["prompt"])
        self.assertEqual(result["rows"]["S01"]["弱気"][FOCUS], "F2")
        self.assertEqual(result["rows"]["S01"]["再応答"]["応答対象"], "F2")
        self.assertIsNone(result["rows"]["S02"]["再応答"])
        self.assertEqual(result["rows"]["S02"]["弱気"][FOCUS], SKIP)
        self.assertIsNone(result["rows"]["S06"]["弱気"])
        self.assertEqual(result["rows"]["S06"]["強気"], SKIP)
        self.assertEqual(result["lead"], SKIP)
        self.assertNotIn("S06", script.jobs["bear"]["schema"]["properties"])
        self.assertNotIn("S02", script.jobs["reply"]["schema"]["properties"])
        for name in ("lead", "single"):
            for excluded in ("S04", "S05", "S07"):
                self.assertNotIn(excluded, script.jobs[name]["schema"]["properties"]["優先"]["enum"])
        base = Script()
        self.assertTrue(review(self.cases, base)["complete"])
        for key, job in base.jobs.items():
            self.assertEqual(job, script.jobs[key])

    def test_no_free_text_or_identity(self):
        for row in self.raw.values():
            row["name"] = row["date"] = row["research"]["screen"]["amount"] = "do-not-send"
            row["research"]["raw"] = "do-not-send"
        script = Script()
        review(public_cases(self.raw), script)
        self.assertNotIn("do-not-send", json.dumps(script.jobs))
        for target, key, value in (("missing", "news", "free"), ("signals", "T1", True),
                                   ("signals", "unused", 1), ("screen", "status", "free")):
            rows = fictional()
            rows["S01"]["research"][target][key] = value
            with self.assertRaises(ValueError):
                public_cases(rows)
        with self.assertRaises(ValueError):
            public_cases({"company": self.raw["S01"]})

    def test_order_changes_only_the_options(self):
        script = Script()
        prior = {"S03": {"強気": "B1"}}
        for reverse in (False, True):
            challenge(self.cases, prior, script, reverse=reverse)
        normal, reverse = script.jobs.values()
        self.assertEqual(normal["prompt"].split("選択肢から")[0], reverse["prompt"].split("選択肢から")[0])
        options = [j["schema"]["properties"]["S03"]["properties"] for j in script.jobs.values()]
        for k, v in options[0].items():
            self.assertEqual(v["enum"][::-1], options[1][k]["enum"])

    def test_invalid_reply_or_missing_role_holds_only_affected_case(self):
        for name, edit in (("trend", {"根拠": "F1"}), ("fundamental", {"根拠": "F2", "見方": AGREE[0]}),
                           ("bear", {FOCUS: SKIP}), ("reply", {"応答": "仮説維持", "追加根拠": "B1"}),
                           ("reply", {"応答": "仮説維持", "追加根拠": SKIP})):
            def broken(response):
                response["S01"].update(edit)
                return json.dumps(response)
            script = Script({name: broken})
            result = review(self.cases, script)
            self.assertFalse(result["complete"])
            self.assertIsNone(result["lead"])
            self.assertNotIn("S01", script.jobs["lead"]["schema"]["properties"])
            self.assertIsNotNone(result["rows"]["S02"]["統括"])

    def test_rebuttal_keeps_its_target_and_does_not_erase_objection(self):
        def revised(response):
            response["S01"] = {"応答": "仮説維持", "追加根拠": "F3"}
            return json.dumps(response)
        result = review(self.cases, Script({"reply": revised}))
        self.assertTrue(result["complete"])
        row = result["rows"]["S01"]
        self.assertEqual(row["再応答"]["追加根拠"], "F3")
        self.assertEqual(row["弱気"][FOCUS], "F2")
        self.assertEqual(row["再応答"]["応答対象"], "F2")

    def test_fail_closed(self):
        script = Script({"risk": lambda _: None})
        result = review(self.cases, script)
        self.assertFalse(result["complete"])
        self.assertNotIn("lead", script.jobs)
        for text in ("[]", '{"S01":{},"S01":{}}', "bad", '{"S09":{}}'):
            self.assertEqual(parsed(script.jobs["risk"], text), {})
        for label in ("S01", "S04"):
            result = review(self.cases, Script({"lead": lambda a: json.dumps({**a, "優先": label})}))
            self.assertFalse(result["complete"])
            self.assertIsNone(result["lead"])

    def test_zero_and_missing_news(self):
        empty = Script()
        self.assertFalse(review({}, empty)["complete"])
        self.assertFalse(empty.jobs)
        script = Script()
        self.assertTrue(review({"S01": self.cases["S01"]}, script)["complete"])
        self.assertNotIn("news", script.jobs)
        self.assertNotIn("rebound", script.jobs)
        self.assertEqual(set(ITEMS[k][0] for k in self.cases["S01"]["signs"]), {"trend", "breakout", "fundamental"})

    def test_order_probe_excludes_forced_answers_and_discloses_missing(self):
        result = review(self.cases, Script(), probe=True)
        del result["probes"]["bear_reversed"]["S03"]
        stats = stability(self.cases, result)
        self.assertEqual(stats["bear"]["no_alternative"], ["S02"])
        self.assertEqual(stats["bear"]["incomplete"], ["S03"])
        self.assertNotIn("S03", stats["bear"]["compared"])
        self.assertIn("S03", stats["flat"]["compared"])
        self.assertIn("S01", stats["flat"]["focus_changed"])
        self.assertNotIn("S06", stats["flat"]["compared"])
        self.assertEqual(stability(self.cases, review(self.cases, Script())), {})
