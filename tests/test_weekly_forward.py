import hashlib
import json
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import weekly_ai_cost
import weekly_forward
import weekly_hypotheses
from swing.backtest import BENCHMARK_CODE
from tests import test_forward_intake as example
from tests.test_weekly_hypotheses import respond


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class WeeklyForwardTests(unittest.TestCase):
    def setUp(self):
        f = self.f = example.IntakeTest()
        f.seed = 2
        f.setUp()
        self.addCleanup(f.doCleanups)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        plan = next((f.root / "protocol").glob("*.json"))
        calendar = f.root / "calendar.json"
        calendar.write_text(json.dumps(f.cal), encoding="utf-8")
        args = self.args = SimpleNamespace(trial=f.root, history=f.root, out=base / "research",
                                           ideas=base / "ideas", sectors=base / "groups.json",
                                           source=base / "source.pdf", plan_sha=sha(plan),
                                           calendar_sha=sha(calendar), lock_sha=None)
        weekly_hypotheses.run(args.ideas, "fixture", "v1", respond, limit=5)
        args.source.write_bytes(b"fixture")
        self.mapping = dict(as_of=f.days[0], available_by=f.days[1], source="https://example.org/fixture",
                            sha256=sha(args.source),
                            classifications={c: dict(page=1, sector="mock") for c in f.base if c != BENCHMARK_CODE})
        args.sectors.write_text(json.dumps(self.mapping), encoding="utf-8")
        small = patch("weekly_forward.PATHS", 3)
        small.start()
        self.addCleanup(small.stop)

    def invoke(self, action, now=None):
        def snapshot():
            return {p: (sha(p), p.stat().st_mtime_ns) for p in self.f.root.rglob("*") if p.is_file()}

        before = snapshot()
        self.args.action = action
        try:
            with patch("trial_feed.fetch") as fetch, patch("model_calls.collect") as calls:
                result = weekly_forward.run(self.args, now or self.f.start)
                fetch.assert_not_called()
                calls.assert_not_called()
                return result
        finally:
            self.assertEqual(before, snapshot())

    def lock(self):
        result = self.invoke("lock")
        self.assertEqual(result["first"], self.f.days[85])
        self.args.lock_sha = result["sha256"]

    def test_cutoff_and_external_location(self):
        with self.assertRaisesRegex(ValueError, "寄り付き"):
            self.invoke("lock", self.f.at(85).replace(hour=9))
        with self.assertRaisesRegex(ValueError, "引け後"):
            self.invoke("lock", self.f.start.replace(hour=15))
        self.args.out = self.f.root / "other"
        with self.assertRaisesRegex(ValueError, "出力先"):
            self.invoke("lock")

    def test_lock_is_once_and_checked_against_external_digest(self):
        self.lock()
        self.assertEqual(self.invoke("check")["expected"], 0)
        with self.assertRaisesRegex(ValueError, "固定済み"):
            self.invoke("lock")
        with patch("weekly_forward.scripts", return_value={}):
            with self.assertRaisesRegex(ValueError, "研究コード"):
                self.invoke("check")
        with patch.object(self.args, "lock_sha", "0"*64):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                self.invoke("check")
        self.mapping["classifications"][next(iter(self.mapping["classifications"]))]["page"] = 2
        self.args.sectors.write_text(json.dumps(self.mapping), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "資料"):
            self.invoke("check")

    def test_early_and_missing_sessions_do_not_score(self):
        self.lock()
        with self.assertRaisesRegex(ValueError, "タイムゾーン"):
            self.invoke("check", self.f.start.replace(tzinfo=None))
        self.f.capture(86, self.f.rows(84, 86))
        with patch("weekly_forward.evaluate") as evaluate, patch("weekly_replay.simulate") as replay:
            self.assertEqual(self.invoke("check", self.f.at(86))["matched"], 2)
            self.assertEqual(self.invoke("check", self.f.at(87))["missing"], [self.f.days[87]])
            for now in (self.f.at(86), self.f.end):
                with self.assertRaisesRegex(ValueError, "全営業日"):
                    self.invoke("score", now)
            evaluate.assert_not_called()
            replay.assert_not_called()
        self.assertFalse((self.args.out / "results").exists())

    def test_only_after_original_score_and_once(self):
        self.lock()
        with patch("swing.forward.compare", return_value="fixture report"):
            self.f.capture(144, self.f.rows(84, 144))
        original = next((self.f.root / "scores").glob("*.json"))
        content = original.read_bytes()
        original.unlink()
        with self.assertRaisesRegex(ValueError, "採点完了"):
            self.invoke("score", self.f.end)
        original.write_bytes(content)
        result = self.invoke("score", self.f.end)
        self.assertEqual(result, self.invoke("score", self.f.end))
        path = Path(result["result"])
        obj = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(obj["lock_sha"], self.args.lock_sha)
        self.assertEqual(obj["weekly"]["accounts"]["base"], obj["peers"]["accounts"]["base"])
        self.assertIn(result["primary"], {"no_fills", "identical_fills", "compared"})
        cost = weekly_ai_cost.analyze(obj, 50, self.args.lock_sha)
        self.assertEqual(cost["mechanical"]["status"], result["primary"])
        for wrong in (None, "0"*64):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                weekly_ai_cost.analyze(obj, 50, wrong)
        path.write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "既存"):
            self.invoke("score", self.f.end)
        self.assertEqual(path.read_text(), "{}")

    def test_history_requires_prices_and_recent_units_but_allows_old_units(self):
        before = self.f.base
        after = deepcopy(before)
        code = next(k for k in before if k != BENCHMARK_CODE)
        cutoff = self.f.days[84]
        after[code][0] = replace(after[code][0], volume=1)
        weekly_forward.match_history(before, after, cutoff)
        after[code][-20] = replace(after[code][-20], volume=1)
        with self.assertRaisesRegex(ValueError, "取引単位"):
            weekly_forward.match_history(before, after, cutoff)
        after[code][-20] = before[code][-20]
        after[code][0] = replace(after[code][0], c=1)
        with self.assertRaisesRegex(ValueError, "四本値"):
            weekly_forward.match_history(before, after, cutoff)

    def test_different_candidates_stop_the_check(self):
        self.lock()
        self.f.capture(85, self.f.rows(84, 85))
        with patch("weekly_forward.portfolios", side_effect=[{weekly_forward.WIDTH: ["a"]},
                                                              {weekly_forward.WIDTH: []}]):
            with self.assertRaisesRegex(ValueError, "候補"):
                self.invoke("check", self.f.at(85))
