from copy import deepcopy
from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from swing.forward import digest
import team_controls as controls


def sample():
    labels = ["S01", "S02"]
    initial = {k: dict(単独=dict(評価="追跡"), 統括=dict(評価="追跡" if k == "S01" else "慎重")) for k in labels}
    first = dict(state="complete", comparison=dict(complete=True, rows=initial))
    base = dict(model="model-a", rows={k: {} for k in labels}, trial=digest(first), finished="2026-10-02T20:00:00+09:00")
    reg = dict(date="2026-10-02", checksum="policy", initial=base,
               frozen_at="2026-10-02T21:00:00+09:00", deadline="2026-10-05T09:00:00+09:00")
    log = dict(started="2026-10-04T10:00:00+09:00", finished="2026-10-04T10:01:00+09:00")
    positions = {"S02": dict(仮説=dict(values=["支持を維持", "判断保留", "支持を弱める", "支持を維持"]))}
    study = dict(state="complete", logs=[log]*8, rows=dict(original=positions, peer=positions), topics={"S02": {}})
    probe = dict(state="complete", logs=[log]*6, rows={
        "S01": dict(評価=dict(values=["慎重", "追跡", "追跡", "判断保留"])),
        "S02": dict(評価=dict(values=["追跡", "慎重", "慎重", "追跡"]))})
    return reg, first, study, probe, "model-b"


class ControlTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "registered"
        self.args = sample()
        self.reg = self.args[0]
        self.data = controls.prepare(*self.args)

    def test_fixed_roles_and_both_orders(self):
        before = digest(self.reg)
        selected = self.data["selected"]
        self.assertEqual(selected["single"], ["S01", "S02"])
        self.assertEqual(selected["lead"], selected["shown"])
        self.assertEqual(selected["lead"], ["S01"])
        self.assertEqual(selected["blind"], ["S02"])
        self.assertEqual(selected["blind_reversed"], ["S01"])
        self.assertEqual(selected["shown_reversed"], ["S02"])
        self.assertEqual(selected["original_facts"], ["S02"])
        self.assertEqual(selected["peer_debate"], [])
        self.assertEqual(selected["peer_debate_reversed"], ["S02"])
        self.assertEqual(self.data["missing"], {})
        self.assertEqual(self.data["policy"]["primary"], 5)
        self.assertEqual(digest(self.reg), before)

    def test_clock_and_first_write_only(self):
        for time in ("2026-10-04T10:00:59+09:00", "2026-10-05T09:00:00+09:00", "2026-10-04T11:00:00"):
            with self.assertRaises(ValueError):
                controls.register(self.path, self.reg, self.data, lambda: datetime.fromisoformat(time))
        self.assertFalse((self.path.parent / "controls").exists())
        clock = Mock(return_value=datetime.fromisoformat("2026-10-04T23:59:59+00:00"))
        result, fresh = controls.register(self.path, self.reg, self.data, clock)
        self.assertTrue(fresh)
        clock.side_effect = AssertionError
        self.assertEqual(controls.register(self.path, self.reg, self.data, clock), (result, False))
        for changed in (dict(models=["a", "b"]), dict(registration="other"), dict(selected={})):
            with self.assertRaises(ValueError):
                controls.register(self.path, self.reg, dict(self.data, **changed), clock)
        self.assertEqual(controls.register(self.path, self.reg, self.data), (result, False))

    def test_no_topics_and_incomplete_trials_are_different(self):
        reg, first, study, probe, peer = self.args
        no_topics = dict(state="not_applicable", logs=[], rows={})
        data = controls.prepare(reg, first, no_topics, probe, peer)
        self.assertEqual(len(data["missing"]), 8)
        self.assertTrue(all(s == "no_topics" for s in data["missing"].values()))
        for invalid in (dict(state="held"), dict(study, logs=[])):
            with self.assertRaises(ValueError):
                controls.prepare(reg, first, invalid, probe, peer)
        with self.assertRaises(ValueError):
            controls.prepare(reg, first, study, dict(probe, state="held"), peer)
        with self.assertRaises(ValueError):
            controls.prepare(reg, first, study, probe, "model-a")
        wrong = deepcopy(probe)
        wrong["rows"]["S01"]["評価"]["values"][2] = "慎重"
        with self.assertRaises(ValueError):
            controls.prepare(reg, first, study, wrong, peer)
        with self.assertRaises(ValueError):
            controls.prepare(reg, dict(first, date="changed"), study, probe, peer)
