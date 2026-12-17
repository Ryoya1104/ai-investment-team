import unittest

import team_condition_changes as changes
import team_reply_conditions as study
from tests.test_team_reply_conditions import packet, correct


class ChangesTest(unittest.TestCase):
    def test_fact_and_direction(self):
        tests = [(("中立", "判定困難"), "中立と判定困難"), (("弱める", "中立"), "方向の判断と中立"),
                 (("弱める", "判定困難"), "方向の判断と判定困難"), (("補強", "弱める"), "方向が反対")]
        for (a, b), expected in tests:
            self.assertEqual(changes.gap(a, b), expected)
            self.assertEqual(changes.gap(b, a), expected)
            self.assertEqual(changes.gap(a, a), "同じ")

    def test_one_axis_and_both(self):
        for a in [False, True]:
            for b in [False, True]:
                self.assertEqual(changes.changes([False, a, b, False]), changes.DRIVERS[a, b])
        self.assertEqual(changes.changes([False, False, False, True]), changes.BOTH)

    def test_next_does_not_change_weight(self):
        panel = packet()
        key, = panel
        record = study.study(panel, lambda actor, req: correct(panel, req))
        for order in study.ORDERS:
            for actor in study.ACTORS:
                row = record["rounds"][order]["answer"][actor][key]
                row.update({k: "中立" for k in study.SCENES})
                row["次の確認"] = "両方"
        record["rounds"]["reverse"]["answer"]["peer"][key]["次の確認"] = "支え側"
        subject = changes.evaluate(record, key)
        self.assertEqual(set(subject["differences"].values()), {"同じ"})
        peer = subject["periods"]["peer"]
        self.assertEqual(peer["next"], changes.VARIED)
        self.assertEqual(peer["stable"], changes.DRIVERS[False, False])
        record["rounds"]["reverse"]["answer"]["peer"][key]["両方反転"] = "弱める"
        updated = changes.evaluate(record, key)
        self.assertEqual(updated["differences"]["両方反転"], changes.VARIED)
        self.assertIn("両方の同時反転でのみ変化", changes.details(updated))
        self.assertIn("同じ　3件", changes.overview(record, panel))
