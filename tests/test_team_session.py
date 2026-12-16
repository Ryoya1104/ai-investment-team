import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import chatgpt_research as cli
from earnings_study import read
from swing.forward import digest
import team_session as trials
from tests.test_team_exchange import Script


def events(model=None):
    stream = [dict(type="thread.started"), dict(type="turn.started"),
              dict(type="item.completed", item=dict(type="agent_message", text="{}")),
              dict(type="turn.completed", usage=dict(input_tokens=12, cached_input_tokens=5, output_tokens=7))]
    if model:
        stream[1]["model"] = model
    return stream


def encode(stream):
    return "\n".join(json.dumps(line) for line in stream).encode()


class RunnerTest(unittest.TestCase):
    def test_no_api_or_tools(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": "example", "CODEX_API_KEY": "example",
                                       "OPENAI_BASE_URL": "example", "UNRELATED": "example"}):
            self.assertNotIn("example", cli.environment().values())
        args = cli.arguments("binary", "schema", "gpt-demo")
        for expected in ("--ignore-user-config", "--ephemeral", "read-only", "shell_tool", "apps",
                         'forced_login_method="chatgpt"', 'web_search="disabled"'):
            self.assertIn(expected, args)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", args)
        with self.assertRaises(ValueError):
            cli.arguments("binary", "schema", "--bad")
        with patch("subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=b"API", stderr=b"")) as call:
            with self.assertRaises(ValueError):
                cli.infer("binary", "gpt-demo", {})
            self.assertEqual(call.call_count, 1)

    def test_usage_and_events(self):
        result = cli.decode(encode(events()), "gpt-demo")
        self.assertIsNone(result["reported_model"])
        self.assertEqual(result["output_tokens"], 7)
        self.assertEqual(cli.decode(encode(events("gpt-demo")), "gpt-demo")["reported_model"], "gpt-demo")
        altered = events()
        altered[2]["item"]["type"] = "command_execution"
        bad = events()
        bad[-1]["usage"]["output_tokens"] = True
        for stream in ([], altered, bad, events("other"), events()[:-1], events() + events()):
            with self.assertRaises(ValueError):
                cli.decode(encode(stream), "gpt-demo")


class SessionTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.meta, self.cases = trials.source(None)
        self.plan = trials.plan_for(self.root, self.meta, self.cases, "test", {"login": "fixture"})
        self.script = Script()
        self.calls = []

    def call(self, model, job):
        self.calls.append(job["name"])
        return dict(text=self.script(job), ms=40, input_tokens=120, output_tokens=17,
                    cached_input_tokens=0, reported_model=model)

    def test_limit_resume_probes_and_offline_replay(self):
        stop, n = trials.evaluate(self.root, self.plan, self.cases, 1, self.call)
        self.assertEqual((n, stop["stopped_at"]), (1, "trend"))
        report, n = trials.evaluate(self.root, self.plan, self.cases, 10, self.call)
        self.assertEqual((n, report["state"]), (10, "complete"))
        self.assertEqual(self.calls.count("single"), 1)
        self.assertEqual(len(report["logs"]), 11)
        with patch("subprocess.run", side_effect=AssertionError):
            replay, fresh = trials.run(self.root, None, 0, False)
        self.assertEqual(replay, report)
        self.assertEqual(fresh, 0)
        extended, n = trials.evaluate(self.root, self.plan, self.cases, 3, self.call, probe=True)
        self.assertEqual((n, extended["state"]), (3, "complete"))
        self.assertEqual(extended["comparison"]["rows"], report["comparison"]["rows"])
        self.assertEqual(trials.run(self.root, None, 0, True), (extended, 0))

    def test_failure_kept_private_and_held(self):
        def failure(*args):
            raise ValueError("private string")
        report, n = trials.evaluate(self.root, self.plan, self.cases, 4, failure)
        self.assertEqual((n, report["stopped_at"]), (1, "single"))
        self.assertEqual(report["logs"][0]["status"], "failed")
        for path in self.root.rglob("*.json"):
            self.assertNotIn("private string", path.read_text(encoding="utf-8"))
        for _ in range(2):
            repeat, fresh = trials.evaluate(self.root, self.plan, self.cases, 2, self.call)
            self.assertEqual((repeat, fresh), (report, 0))
        self.assertEqual(self.calls, [])

    def test_interrupted_started_marker_and_tampered_answer(self):
        trials.evaluate(self.root, self.plan, self.cases, 1, self.call)
        first = self.root / "calls" / "single" / (self.plan["date"] + ".json")
        data = read(first)
        data["response"]["text"] = "{}"
        first.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ValueError):
            trials.evaluate(self.root, self.plan, self.cases, 2, self.call)
        first.unlink()
        held, n = trials.evaluate(self.root, self.plan, self.cases, 2, self.call)
        self.assertEqual(n, 0)
        self.assertEqual(held["logs"][0]["status"], "interrupted")

    def test_changed_plan_request_and_tampered_review(self):
        trials.evaluate(self.root, self.plan, self.cases, 11, self.call)
        with self.assertRaises(ValueError):
            trials.plan_for(self.root, self.meta, self.cases, "different", self.plan["settings"])
        with self.assertRaises(ValueError):
            trials.plan_for(self.root, {**self.meta, "cutoff": "different"}, self.cases)
        with self.assertRaises(ValueError):
            trials.evaluate(self.root, self.plan, {})
        review = self.root / "review" / (self.plan["date"] + ".json")
        data = read(review)
        data["state"] = "wrong"
        data["checksum"] = digest({k: v for k, v in data.items() if k != "checksum"})
        review.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ValueError):
            trials.run(self.root, None, 0, False)
        path = self.root / "calls" / "single" / "request" / review.name
        path.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            trials.run(self.root, None, 0, False)

    def test_missing_call_never_reissued_after_final(self):
        trials.evaluate(self.root, self.plan, self.cases, 11, self.call)
        first = self.root / "calls" / "single"
        first.rename(self.root / "moved")
        with self.assertRaises(ValueError):
            trials.evaluate(self.root, self.plan, self.cases, 1, self.call)
        self.assertEqual(self.calls.count("single"), 1)
