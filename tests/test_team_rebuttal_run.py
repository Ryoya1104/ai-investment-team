from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import team_rebuttal_run as runs
from tests.test_team_hypotheses import history
from tests.test_team_rebuttal import sources


class RunTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        earlier, _, topics, rounds = sources()
        self.packets = {d: runs.packet(d, d+"T15:30:00+09:00", [], earlier, topics, rounds, [d])
                        for d in ("2026-03-02", "2026-04-01")}
        self.calls = []

    def answer(self, model, job):
        self.calls.append((model, job["name"]))
        rows = {}
        for q, text in job["schema"]["properties"].items():
            rows[q] = {field: spec["enum"][0] for field, spec in text["properties"].items()}
        return dict(text=json.dumps(rows), ms=1, input_tokens=2, output_tokens=1,
                    cached_input_tokens=0, reported_model=model)

    def test_resume_two_days_replay_and_identity(self):
        first, count = runs.conduct(self.out, self.packets, {}, 3, self.answer)
        self.assertEqual(count, 3)
        self.assertEqual(first[min(first)]["state"], "held")
        done, count = runs.conduct(self.out, self.packets, {}, 48, self.answer)
        self.assertEqual(count, 45)
        self.assertEqual([r["state"] for r in done.values()], ["complete", "complete"])
        self.assertEqual(len(self.calls), 48)
        self.assertEqual(set(name for name, job in self.calls), set(runs.history.MODELS))
        self.assertEqual(runs.conduct(self.out, self.packets, {}), (done, 0))
        with self.assertRaises(ValueError):
            runs.conduct(self.out, self.packets, {"cli": "changed"})
        changed = deepcopy(self.packets)
        changed[min(changed)][0]["horizon"] = 1
        with self.assertRaises(ValueError):
            runs.conduct(self.out, changed, {})

    def test_unstarted_mismatched_and_bad_limits(self):
        for limit in (0, 49, -1):
            with self.assertRaises(ValueError):
                runs.conduct(self.out, self.packets, {}, limit, self.answer)
        with self.assertRaises(ValueError):
            runs.conduct(self.out, self.packets, {}, 1, self.answer, through="2026-03-03")
        self.packets[min(self.packets)][1].clear()
        with self.assertRaises(ValueError):
            runs.conduct(self.out, self.packets, {}, 1, self.answer)
        self.assertEqual(self.calls, [])

    def test_recalculate_from_original_period(self):
        series = history([100]*98 + [120, 110, 130, 90])
        original = runs.paths.signals(series, 99, {"trend", "breakout"})
        days = [b.date for b in series[100:]]
        def read(bars, signals=original):
            return runs.latest(signals, "12340", series[99].date, days, bars)
        self.assertEqual(read(series)["T1"], -1)
        self.assertEqual(read(None), {})
        with self.assertRaises(ValueError):
            read(series[:-1])
        with self.assertRaises(ValueError):
            read([*series[:-1], series[-2]])
        with self.assertRaises(ValueError):
            read(series, dict(original, T1=-1))

    def test_prices_do_not_fill_in_financial_disclosure(self):
        old, _, topics, rounds = sources()
        codes = {"S01": "12340"}
        args = ("2026-03-02", "2026-03-02T15:30:00+09:00", ["2026-03-03"], old, topics, rounds, [])
        with self.assertRaises(ValueError):
            runs.packet(*args)
        info, items = runs.packet(*args, {}, codes)
        self.assertEqual(info["horizon"], 1)
        rows = runs.debate.panel(items, "normal")
        self.assertTrue(all(x["expected"]["判定"] == runs.debate.UNKNOWN for x in rows.values()))
