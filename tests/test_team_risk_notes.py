from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_risk_notes as risk
from tests.test_team_monthly_priority import group
from tests.test_team_priority_view import sample as page_data
from tests.test_team_priority_risk import reply, sample

SHOWN = dict(確認="要確認", 注目="T2")
BLIND = dict(確認="要確認", 注目="T4")


def item(before=None, after=None):
    data = group()
    return risk.assess("S01", data["cases"]["S01"], data["prior"]["S01"], SHOWN,
                       before or [BLIND]*3, after or [SHOWN]*3, data["topics"], data["rounds"])


class SeparateRiskTests(unittest.TestCase):
    def test_both_reasons_and_duplicate_focus(self):
        row = item()
        self.assertEqual(row["fields"], {"確認": "一致", "注目": "議論の表示で相違"})
        self.assertEqual(set(row["notes"]), {"T2", "T4"})
        self.assertTrue(row["notes"]["T2"]["shared"])
        self.assertTrue(row["notes"]["T2"]["covered"])
        self.assertIn("応答後の弱気", row["notes"]["T2"]["follow"])
        page = risk.display(row, SHOWN, company="<会社>")
        self.assertIn("&lt;会社&gt;", page)
        self.assertIn("主な反証と同じ材料", page)
        self.assertEqual(page.count("発言を伏せた場合"), 4)
        self.assertNotIn("<会社>", page)

    def test_missing_or_changed_and_forced(self):
        missing = dict(確認="要確認", 注目="資料不足")
        row = item([missing, missing], [SHOWN, missing])
        self.assertEqual(row["fields"]["注目"], "揺れあり")
        self.assertIn("指定されていません", row["notes"]["資料不足"]["follow"])
        data = group()
        case = dict(data["cases"]["S01"], gate="unknown_schedule")
        decisions = [dict(確認="要確認", 注目="仮条件")]*2
        forced = risk.assess("S01", case, {}, decisions[0], decisions, decisions, {}, {})
        self.assertEqual(forced["fields"]["確認"], "仮条件で要確認に限定")
        with self.assertRaises(ValueError):
            risk.assess("S01", case, {}, decisions[0], [dict(確認="追跡可", 注目="T3")]*2, decisions, {}, {})
        with self.assertRaises(ValueError):
            risk.display(row, BLIND)

    def test_reject_mismatch_and_missing_material(self):
        data = group()
        case, prior = data["cases"]["S01"], data["prior"]["S01"]
        with self.assertRaises(ValueError):
            item(after=[BLIND]*3)
        with self.assertRaises(ValueError):
            item(before=[SHOWN]*2)
        with self.assertRaises(ValueError):
            risk.material(case, "N2")
        with self.assertRaises(ValueError):
            risk.follow(case, "T2", prior, data["topics"], dict(response={}, after={}), "S01")
        with self.assertRaises(ValueError):
            risk.material(dict(case, missing={}), "資料不足")

    def test_monthly_selection_and_no_fresh_session(self):
        data = group()
        prior = sample()
        rows = risk.study.examine(prior, lambda actor, job: reply(job["name"], "要確認"))
        bundle = (None, {"day": (None, data)})
        decisions = {"day": dict(risks=prior["shown"])}
        with (patch.object(risk.study, "from_priority", return_value=(None, {})),
              patch.object(risk.study, "conduct", return_value=({"day": rows}, 0)),
              patch.object(risk.study, "summarize")):
            notes = risk.monthly(bundle, decisions)
            self.assertEqual(notes["day"]["S01"], item())
            self.assertIn("延べ1社", risk.overview(notes))
        with (patch.object(risk.study, "from_priority", return_value=(None, {})),
              patch.object(risk.study, "conduct", return_value=({"day": rows}, 1))):
            with self.assertRaises(ValueError):
                risk.monthly(bundle, decisions)

    def test_registered_daily_pair_only(self):
        data = group()
        first = dict(comparison=dict(rows={"S01": dict(data["prior"]["S01"], リスク=SHOWN)}))
        probe = dict(rows={"S01": dict(注目=dict(values=["T4", "T4", "T2", "T2"]),
                                      確認=dict(values=["要確認"]*4), constrained=False)})
        plan = dict(date="2026-01-02")
        reg = dict(date="2026-01-01", initial=dict(plan=digest(plan)), checksum="frozen")
        record = dict(models=["alpha", "beta"], visibility=digest(probe), registration="frozen")
        prior = dict(state="complete", rounds=data["rounds"])
        args = Path("folder"), Path("ledger"), reg, plan, data["cases"], first, {}
        with (patch.object(risk, "read", return_value=record),
              patch.object(risk.controls, "verify", return_value=(record, False)),
              patch.object(risk.study.visibility, "conduct", return_value=(probe, 0)),
              patch.object(risk.dialogue, "evaluate", return_value=(prior, 0)),
              patch.object(risk.team_cross, "targets", return_value=data["topics"])):
            notes = risk.live(*args)
            self.assertEqual(notes["S01"], item([BLIND]*2, [SHOWN]*2))
            record["visibility"] = "other"
            with self.assertRaises(ValueError):
                risk.live(*args)

    def test_unrelated_review_not_shown(self):
        import team_priority_view
        args = page_data()
        with self.assertRaises(ValueError):
            team_priority_view.render(*args, independent={"2026-11-02": {"S01": deepcopy(item())}})
