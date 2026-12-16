from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from swing.forward import digest
from swing.record_store import save_once
import team_history_trial as trial
import team_monthly_trial as monthly
from tests.test_team_exchange import Script
from tests.test_team_history_trial import source


class MonthlyTrialTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.previous, self.folder = Path(tmp.name) / "first", Path(tmp.name) / "monthly"
        self.settings = dict(cli="mock")
        self.script, self.calls = Script(), []
        old = source()
        self.old = dict(old, checksum=digest(old))
        self.file = save_once(self.previous / "history", old["date"], self.old, indent=2)
        past = next(iter(old["packets"]))
        day = date.fromisoformat(past)
        before, after = [(day+timedelta(days=k)).isoformat() for k in (-1, 1)]
        base = deepcopy(old["packets"][past])
        self.days = [before, past, after]
        self.source = dict(date=old["date"], overlap=[past], settings=dict(rebound_guard=True),
                           packets={before: dict(base, date=before), past: base, after: dict(date=after, rows={})})

    def mock(self, model, job):
        self.calls.append(job)
        return dict(text=self.script(job), ms=1, input_tokens=2, output_tokens=3,
                    cached_input_tokens=0, reported_model=model)

    def history(self):
        args = self.previous, self.old
        for guarded in (False, True):
            trial.conduct(*args, self.settings, 154, self.mock, guarded=guarded)
            trial.conduct(*args, seal=True, guarded=guarded)
        self.calls.clear()
        return self.source, *monthly.earlier(self.source, self.file)

    def test_only_matching_prior_results_reused(self):
        with self.assertRaises(ValueError):
            monthly.earlier(self.source, self.file)
        inputs = self.history()
        before, past, after = self.days
        with self.assertRaises(ValueError):
            monthly.conduct(self.folder, inputs, dict(cli="other"), 2, self.mock)
        with self.assertRaises(ValueError):
            monthly.conduct(self.folder, inputs, self.settings, 45, self.mock)
        with self.assertRaises(ValueError):
            monthly.conduct(self.folder, inputs, self.settings, 1, self.mock, through="2000-04-01")
        self.assertFalse(self.calls)
        part, n = monthly.conduct(self.folder, inputs, self.settings, 2, self.mock, through=before)
        self.assertEqual(n, 2)
        self.assertNotIn("protocol", part[before])
        with self.assertRaises(ValueError):
            monthly.conduct(self.folder, inputs, seal=True)
        result, n = monthly.conduct(self.folder, inputs, self.settings, 44, self.mock)
        self.assertEqual(list(result), self.days)
        self.assertEqual(n+2, len(self.calls))
        self.assertEqual(len(self.calls), 21)
        self.assertNotIn("rebound", [job["name"] for job in self.calls])
        for job in self.calls:
            for private in ["90120", "NEVER_SEND", *self.days]:
                self.assertNotIn(private, job["prompt"])
        self.assertEqual(result[past], inputs[1][past])
        self.assertEqual(result[after]["state"], "no_candidates")
        self.assertEqual([sum(c.values()) for c in monthly.counts(result, inputs[1])], [21, 21])
        self.assertFalse((self.folder / "sessions" / self.old["date"] / past).exists())
        with self.assertRaises(ValueError):
            monthly.verified_results(self.folder, inputs)
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(monthly.conduct(self.folder, inputs, seal=True), (result, 0))
            self.assertEqual(monthly.verified_results(self.folder, inputs), result)
        with self.assertRaises(ValueError):
            monthly.conduct(self.folder, inputs, self.settings, 1, self.mock)
        changed = deepcopy(inputs)
        changed[1][past]["state"] = "held"
        with self.assertRaises(ValueError):
            monthly.verified_results(self.folder, changed)
        altered = deepcopy(self.source)
        altered["packets"][past]["rows"]["S01"]["name"] = "OTHER"
        with self.assertRaises(ValueError):
            monthly.earlier(altered, self.file)
        next(self.previous.glob("sessions/**/calls/single/*.json")).unlink()
        with self.assertRaises(ValueError):
            monthly.earlier(self.source, self.file)

    def test_no_overlap_and_failure_not_retried(self):
        self.source["overlap"] = []
        inputs = self.source, *monthly.earlier(self.source, None)
        def bad(*args):
            raise RuntimeError("private")
        part, n = monthly.conduct(self.folder, inputs, self.settings, 22, bad)
        self.assertEqual(n, 1)
        self.assertNotIn("private", str(part))
        with self.assertRaises(ValueError):
            monthly.conduct(self.folder, inputs, seal=True)
        result, n = monthly.conduct(self.folder, inputs, self.settings, 44, self.mock)
        self.assertEqual(n, 21)
        self.assertEqual(result[self.days[0]]["state"], "held")
        self.assertEqual(sum(monthly.counts(result, {})[0].values()), 22)
        self.assertEqual(monthly.conduct(self.folder, inputs, seal=True), (result, 0))
