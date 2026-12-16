from dataclasses import replace
from datetime import date, timedelta
import unittest

from swing.materials import trend_materials
from team_cross import targets
import team_dashboard as page
from team_examples import fictional
import team_exchange as ex
from team_signals import direction
from tests.test_team_prices import bar
from tests.test_team_exchange import Script


class VolumeLanguageTest(unittest.TestCase):
    def test_flat_sessions_are_in_the_denominator(self):
        items = []
        start = date(2024, 1, 1)
        for i in range(120):
            closing = 101 if i == 100 else 100
            volume = {100: 150, 101: 100}.get(i, 200)
            day = (start + timedelta(days=i)).isoformat()
            items.append(replace(bar(day, "12340", 100, closing), av=volume, volume=volume))
        fields = {m.field: m.value for m in trend_materials(items, len(items)-1)}
        # 上昇日は150、下落日は100、変わらず18日が各200。二つの定義で方向が逆になる。
        self.assertEqual(fields["up_down_volume_ratio"], f"{150 / ((100 + 18*200) / 19):.2f}")
        self.assertEqual(direction(fields["up_down_volume_ratio"], 1), -1)
        self.assertEqual(direction("1.50", 1), 1)

    def test_string_in_all_roles_and_replay(self):
        raw = fictional()
        legacy, current = ex.public_cases(raw), ex.public_cases(raw, include_flat=True)
        self.assertEqual(legacy["S05"]["signs"], current["S05"]["signs"])
        self.assertEqual(legacy["S01"], current["S01"])
        for cases, word in ((legacy, "下落日"), (current, "下落・変わらずの日")):
            script = Script()
            data = ex.review(cases, script, probe=True)
            self.assertTrue(data["complete"])
            for name in ("trend", "single", "bull", "bear", "lead"):
                self.assertIn(word, script.jobs[name]["prompt"])
            case = cases["S05"]
            self.assertIn(word, page.evidence(case, "T5"))
            check = targets(cases, dict(comparison=data), {})["S05"]["論点"]["T5"]
            self.assertIn(word, check)
            self.assertEqual("訂正" in page.volume_note(case), cases is legacy)
        self.assertNotIn("include_flat", str(script.jobs))
