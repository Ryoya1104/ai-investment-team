import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import team_research_run as lab
from tests.test_team_exchange import Script


class ResearchRunTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name)
        self.args = self.out, None, "gpt-a", "gpt-b"
        self.calls = []
        self.script = Script()

    def answer(self, model, job):
        self.calls.append((model, job["name"]))
        name = job["name"].split("_trial")[0]
        if name == "reply" and "追加根拠" not in job["prompt"]:
            name = "prior_reply"
        data = json.loads(self.script(dict(job, name=name)))
        for item in data.values():
            if isinstance(item, dict) and "業績への寄与" in item:
                item["業績への寄与"] = "資料不足"
        return dict(text=json.dumps(data), ms=1, input_tokens=2, output_tokens=2, cached_input_tokens=0,
                    reported_model=model)

    def request(self, limit, through="prior", settings="cli"):
        return lab.execute(*self.args, limit, through=through, settings=dict(cli=settings), runner=self.answer)

    def test_one_budget_and_no_resend(self):
        with patch("subprocess.run", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                lab.run(*self.args)
            self.assertFalse(list(self.out.iterdir()))
            first = self.request(14)
            self.assertEqual((first["state"], first["fresh"], first["stopped_at"]), ("limit", 14, "repeat"))
            self.assertFalse((self.out / "repeat").exists())
            stopped = lab.run(*self.args)
            self.assertEqual((stopped["state"], stopped["stopped_at"], stopped["fresh"]), ("limit", "repeat", 0))
            self.assertEqual(lab.run(*self.args, through="initial")["fresh"], 0)
            with self.assertRaises(ValueError):
                self.request(9, settings="another")
            with self.assertRaises(ValueError):
                lab.execute(*self.args[:-1], "gpt-c", 9, settings=dict(cli="cli"), runner=self.answer)
            self.assertEqual(len(self.calls), 14)
            second = self.request(10)
            self.assertEqual((second["fresh"], second["stopped_at"]), (10, "notes"))
            self.assertEqual(second["state"], "limit")
            self.assertFalse((self.out / "cross").exists())
            result = self.request(42)
            self.assertEqual((result["state"], result["fresh"]), ("complete", 42))
            self.assertEqual(len(self.calls), 66)
            self.assertEqual([x["records"] for x in result["stages"].values()], list(lab.CAPS.values()))
            self.assertEqual(sum(m == "gpt-b" for m, _ in self.calls), 25)
            self.assertEqual(lab.run(*self.args)["fresh"], 0)
            self.assertEqual(self.request(66)["fresh"], 0)
            self.assertEqual(self.request(66, "initial")["stages"], {"initial": result["stages"]["initial"]})
            with self.assertRaises(ValueError):
                lab.run(*self.args[:-1], "gpt-other")
            self.assertEqual(len(self.calls), 66)

    def test_deferred_claims_not_a_failure_and_missing_extension_does_not_start(self):
        self.script = Script(dict(bull=lambda rows: json.dumps({k: dict(強気="留保") for k in rows})))
        self.request(14, "repeat")
        result = lab.run(*self.args)
        self.assertEqual((result["state"], result["stopped_at"]), ("limit", "notes"))
        self.assertFalse((self.out / "notes").exists())
        final = self.request(52)
        self.assertEqual(final["state"], "complete")
        for name in ("repeat", "cross", "dialogue", "synthesis", "evidence", "prior"):
            self.assertEqual(final["stages"][name]["state"], "not_applicable")
            self.assertEqual(final["stages"][name]["fresh"], 0)
        self.assertEqual(lab.run(*self.args)["fresh"], 0)

    def test_explicit_limit_models_and_credentials(self):
        for amount in (-1, True, 67):
            with self.assertRaises(ValueError):
                self.request(amount)
        for name in ("gpt-a", "gpt-a extra", ""):
            with self.assertRaises(ValueError):
                lab.run(*self.args[:-1], name, 1)
        with self.assertRaises(ValueError):
            self.request(1, through="orders")
        with self.assertRaises(ValueError):
            lab.run(*self.args, 1)
        self.assertFalse(self.calls)

    def test_missing_response_or_earlier_failure_not_retried(self):
        def broken(*args):
            self.calls.append("error")
            raise RuntimeError("private error")
        result = lab.execute(*self.args, 66, settings=dict(cli="cli"), runner=broken)
        self.assertEqual((result["state"], result["fresh"]), ("held", 1))
        self.assertNotIn("private error", str(result))
        repeat = self.request(66)
        self.assertEqual((repeat["state"], repeat["fresh"]), ("held", 0))
        self.assertEqual(self.calls, ["error"])
        self.assertEqual(repeat["stages"]["initial"]["reason"], "unavailable")

    def test_invalid_answer_does_not_start_following_stages(self):
        self.script = Script(dict(lead=lambda _: "{}"))
        result = self.request(66)
        self.assertEqual((result["state"], result["stopped_at"]), ("held", "initial"))
        self.assertEqual(len(self.calls), 14)
        self.assertEqual(result["stages"]["initial"]["reason"], "invalid_answer")
        self.assertFalse((self.out / "repeat").exists())
