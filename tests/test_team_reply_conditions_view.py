import unittest

import team_reply_conditions as trial
import team_reply_conditions_view as view
from tests.test_team_reply_conditions import correct, packet


class ConditionsViewTest(unittest.TestCase):
    def test_prior_control_and_question(self):
        panel = packet()
        key, = panel
        record = trial.study(panel, lambda actor, req: correct(panel, req))
        field = "継続"
        for order in trial.ORDERS:
            for stage in view.STEPS:
                for actor in trial.ACTORS:
                    value = record["rounds"][order][stage][actor][key]
                    value.update({k: "中立" for k in trial.SCENES})
            record["rounds"][order]["answer"]["peer"][key][field] = "弱める"
        self.assertEqual(view.counted(panel, record), (dict(unchanged=7, reply=1), 3))
        html = view.choices(panel[key], "peer", key, record)
        self.assertIn("中立 → 中立 → 弱める", html)
        self.assertIn("相手の発言を見せた場合だけ変化", html)
        for order in trial.ORDERS:
            record["rounds"][order]["control"]["peer"][key][field] = "弱める"
            code = view.ratings(record, "peer", key, field)[1]
            self.assertEqual(code, "variable" if order == "forward" else "other")

    def test_grid_and_mixed_days(self):
        for k, (a, b) in trial.SCENES.items():
            self.assertEqual(view.match(dict(status="observed", weak=[-a, a], support=[-b, b])), k)
        self.assertIsNone(view.match(dict(status="observed", weak=[0], support=[1])))
        self.assertIsNone(view.match(dict(status="observed", weak=[1], support=[None])))
        self.assertIsNone(view.match(dict(status="incomplete", weak=[1], support=[1])))
        self.assertIsNone(view.match(dict(status="not_due")))
