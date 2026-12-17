from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from swing.forward import digest
from swing.record_store import save_once
import team_preopen_status as status
from tests.test_team_exchange import Script
from tests.test_team_forward import market_days
from tests.test_team_history_trial import source


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = self.root/"registration"
        self.folder = self.root/"session"
        self.day = "2024-07-31"
        self.now = datetime.fromisoformat("2024-08-01T00:50:00+09:00")
        self.count = 0
        self.settings = dict(cli="test")
        rows = next(iter(source()["packets"].values()))["rows"]
        report = dict(day=self.day, model_calls=0, cutoff="2024-08-01T00:45:00+09:00", stopped=True, rows=rows)
        budget = dict(capital=300000, risk_pct=2, positions=2, earnings_days=3)
        self.snapshot = dict(date=self.day, report=report, budget=budget, stage="light_research", version=4)
        self.path = save_once(self.root/"inputs", self.day, dict(self.snapshot, checksum=digest(self.snapshot)), indent=2)
        self.args = SimpleNamespace(input=self.path, folder=self.folder, revised=None, supplement=False)
        self.client = Mock()
        self.client._get.return_value = market_days()
        for name, value in (("team_notes.restore", {"S01": dict(ticker="9012", notes=[])}),
                            ("light_study.inputs", (None, None, "study")),
                            ("light_study.read_saved", dict(labels={"S01": "90120"})),
                            ("team_extension.root_dir", self.root), ("team_research_run.root_dir", self.root)):
            test = patch(name, return_value=value)
            self.addCleanup(test.stop)
            test.start()
        test = patch("team_session.datetime")
        self.addCleanup(test.stop)
        test.start().now.side_effect = lambda zone: self.now

    def clock(self):
        return self.now

    def answer(self, model, job):
        self.count += 1
        name = job["name"].split("_trial")[0]
        if "優先" in job["schema"]["properties"] and name not in ("lead", "single"):
            name = "lead"
        if name == "reply" and "追加根拠" not in job["prompt"]:
            name = "prior_reply"
        return dict(text=Script()(dict(job, name=name)), ms=1, input_tokens=1,
                    output_tokens=1, cached_input_tokens=0, reported_model=model)

    def research(self, limit, through="prior"):
        return status.lab.execute(self.folder, self.path, *status.MODELS, limit, settings=self.settings,
                                  runner=self.answer, through=through)

    def register(self):
        base = status.forward.initial(self.root, self.folder, self.path)
        return status.forward.register(self.ledger, base, self.clock, lambda: self.client)

    def files(self):
        return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def inspect(self, step, state="ready"):
        before = self.files()
        with patch("subprocess.run", side_effect=AssertionError), \
                patch.object(status.forward, "load_client", side_effect=AssertionError):
            item = status.progress(self.root, self.ledger, self.path, self.folder, self.now)
        self.assertEqual(before, self.files())
        self.assertEqual((item["state"], item["step"]), (state, step))
        self.assertEqual(sum(item["started"].values()), self.count)
        self.assertFalse(item["orders"])
        return item


class StatusTests(Fixture):
    def test_stages(self):
        self.assertEqual(self.inspect("initial")["upper"], 80)
        self.research(3)
        item = self.inspect("initial")
        self.assertEqual(item["left"]["initial"], 11)
        self.research(14, "initial")
        self.assertIsNone(self.inspect("register")["deadline"])
        self.register()
        self.inspect("repeat")
        self.research(2)
        self.assertEqual(self.inspect("repeat")["left"]["repeat"], 6)
        self.research(52)
        self.inspect("visibility")
        plan, cases, first, _ = status.team_extension.baseline(self.folder, self.path)
        for amount, next_step in [(2, "visibility"), (4, "controls")]:
            status.risk.conduct(self.folder, plan, plan, cases, first, amount, self.answer)
            self.inspect(next_step)
        status.team_controls.run(self.root, self.ledger, self.path, self.folder, status.MODELS[1], self.clock)
        self.assertEqual(self.inspect("deliberation")["upper"], 8)
        base, packets, settings, _ = status.debate.inputs(self.args)
        status.debate.conduct(base, packets, settings, 3, self.answer)
        self.assertEqual(self.inspect("deliberation")["upper"], 5)
        status.debate.conduct(base, packets, settings, 5, self.answer)
        self.assertEqual(self.inspect("separate")["upper"], 0)
        status.extra.verify(self.root, self.ledger, self.args, self.clock)
        self.now += timedelta(days=2)
        item = self.inspect("done", "complete")
        self.assertEqual(len(item["registrations"]), 3)
        self.assertEqual(item["upper"], 0)
        (self.root/"controls"/(self.day+".json")).unlink()
        with self.assertRaises(ValueError):
            status.progress(self.root, self.ledger, self.path, self.folder, self.now)

    def test_unavailable_answer_is_not_a_remaining_call(self):
        def interrupted(model, job):
            self.count += 1
            raise RuntimeError("do not repeat")

        status.lab.execute(self.folder, self.path, *status.MODELS, 14, settings=self.settings, runner=interrupted)
        result = self.inspect("initial", "held")
        self.assertEqual(result["uncertain"], ["initial"])
        self.assertEqual(result["left"]["initial"], 13)
        self.assertEqual(self.research(14)["fresh"], 0)
        self.inspect("initial", "held")

    def test_expired_and_future(self):
        with self.assertRaises(ValueError):
            status.progress(self.root, self.ledger, self.path, self.folder, self.now-timedelta(hours=1))
        self.research(14, "initial")
        self.register()
        self.now = self.now.replace(hour=9, minute=0)
        self.inspect("repeat", "closed")

    def test_stale_registration_and_changed_attempt(self):
        self.research(14, "initial")
        self.register()
        with self.assertRaises(ValueError):
            status.progress(self.root, self.ledger, self.path, self.root/"other", self.now)
        next((self.folder/"calls").glob("*/started")).write_text("stale", encoding="ascii")
        with self.assertRaises(ValueError):
            status.progress(self.root, self.ledger, self.path, self.folder, self.now)
