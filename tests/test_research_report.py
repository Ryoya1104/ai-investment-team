import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path

import candidate_order
import signal_outcomes
import weekly_hypotheses
import weekly_replay
import weekly_trials
from research_report import main, render, yen
from swing.backtest import BENCHMARK_CODE
from swing.record_store import save_once
from swing.synthetic import make_market
from tests.test_weekly_hypotheses import respond


class ReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.ideas = weekly_hypotheses.run(cls.root / "ideas", "<test>", "v1", respond, limit=5)
        data = make_market(7, 160)
        bench = data[BENCHMARK_CODE]
        args = data, bench[90].date, bench[-1].date
        cls.period = (weekly_trials.experiment(*args, paths=3),
                      candidate_order.experiment(*args, paths=3),
                      signal_outcomes.experiment(*args),
                      weekly_replay.experiment(*args, folder=cls.root / "ideas", paths=3))

    def test_only_aggregates_in_standalone_document(self):
        data = tuple(deepcopy(i) for i in self.period)
        html = render([data], self.ideas)
        self.assertIn("default-src 'none'", html)
        self.assertIn("&lt;test&gt;", html)
        self.assertIn('name="period"', html)
        self.assertIn("5つの状況", html)
        self.assertIn(yen(self.period[0]["accounts"]["base"]["profit"]), html)
        for hidden in ("<test>", "<script", "http://", "https://", self.period[0]["data"],
                       self.ideas["rows"]["loss"]["proposal"]["hypothesis"]):
            self.assertNotIn(hidden, html)
        self.assertEqual(data, self.period)
        self.assertEqual(yen(None), "保留")
        self.assertEqual(yen(-0.01), "0円")
        self.assertEqual(yen(-11234.1), "−11,234円")
        with self.assertRaises(ValueError):
            yen(float("nan"))

    def test_period_paths_sources_model_and_outcomes_must_agree(self):
        for idx, key, replacement in ((0, "data", "other"), (1, "seed", 42), (1, "bps", 25),
                                      (2, "date", "2050-06-01"), (2, "summary", {}),
                                      (3, "proposals", "different"), (3, "menu", {}),
                                      (3, "path_method", "different")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                values = deepcopy(self.period)
                values[idx][key] = replacement
                render([values], self.ideas)
        with self.assertRaises(ValueError):
            render([self.period] * 2, self.ideas)
        copy = deepcopy(self.period)
        copy[1]["accounts"]["base"]["profit"] = 12345678
        with self.assertRaises(ValueError):
            render([copy], self.ideas)
        copy = deepcopy(self.period)
        copy[2]["paths"]["low_first"]["net"] += 1
        with self.assertRaises(ValueError):
            render([copy], self.ideas)

    def test_cli_reuse_and_protect_existing_files(self):
        files = [str(save_once(self.root / str(i), r["date"], r, indent=2))
                 for i, r in enumerate(self.period)]
        args = ["--ideas", str(self.root / "ideas"), "--period", *files, "--out"]
        out = self.root / "test.html"
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            main(args + [str(out)])
            first = out.stat().st_mtime_ns
            main(args + [str(out)])
            self.assertEqual(first, out.stat().st_mtime_ns)
            other = self.root / "other.html"
            other.write_text("test", encoding="utf-8")
            with self.assertRaises(SystemExit):
                main(args + [str(other)])
            self.assertEqual(other.read_text(encoding="utf-8"), "test")
            with self.assertRaises(SystemExit):
                main(args + [str(self.root / "data.json")])
