import unittest
from unittest.mock import patch

import team_daily_review as daily
import team_dashboard as dashboard
import team_note_scope as scope

FLAG = "SigChgInC"
DETAIL = dict(notes=[FLAG])
INITIAL = dict(gate="passed", signs=dict(F5=0))
REVISED = dict(INITIAL, notes=[FLAG])
ROW = {"再応答": None, "強気": "T3", "リスク": {"確認": "要確認", "注目": "F5"}}


class ScopeTests(unittest.TestCase):
    def test_old_selection_and_local_note(self):
        self.assertNotIn("連結範囲", dashboard.risk_reason(INITIAL, ROW, DETAIL))
        sample = dict(single="S01", lead="留保", rows={"S01": ROW})
        text = dashboard.reason(sample, {"S01": INITIAL}, {"S01": DETAIL})
        reason, separate = text.split("。", 1)
        self.assertIn("注記の存在のみ", reason)
        self.assertNotIn("連結範囲", reason)
        self.assertIn("元資料で別に確認", separate)
        self.assertIn("連結範囲", separate)
        self.assertIn("寄与額は未確認", dashboard.note_box(DETAIL, INITIAL))

    def test_first_with_explicit_note(self):
        self.assertIn("連結範囲", dashboard.risk_reason(REVISED, ROW, DETAIL))
        self.assertEqual(scope.extra(REVISED, ROW, DETAIL), "")
        text = dashboard.note_box(DETAIL, REVISED)
        self.assertIn("注記の種類も含めました", text)
        self.assertNotIn("補足の", text)
        self.assertNotIn("ことだけ", text)

    def test_daily_supplement_has_separate_note(self):
        bundle = dict(revised=True, horizons={}), None, None, {}, None
        with (patch.object(daily, "monitored", return_value=""),
              patch.object(daily.dash, "volume_note", return_value=""),
              patch.object(daily, "overlap", return_value=""),
              patch.object(daily.dash, "debate", return_value=""),
              patch.object(daily.dash, "evidence_rows", return_value=""),
              patch.object(daily, "followup", return_value="")):
            text = daily.dossier("S01", "社", bundle, INITIAL, ROW, DETAIL, REVISED, {}, "", "", "")
        self.assertIn("注記の存在のみ", text)
        self.assertIn("補足の第4版では、注記の種類も伝えました", text)
        self.assertIn("連結範囲", text)

    def test_missing_or_wrong_notes(self):
        self.assertEqual(scope.panel(dict(signs={}), dict(notes=[])), "")
        with self.assertRaises(ValueError):
            scope.selection(dict(signs={}), dict(notes=[]))
        for case, notes in [(INITIAL, []), (dict(signs={}), [FLAG]), (REVISED, ["ChgAcEst"]),
                            (INITIAL, [FLAG]*2), (INITIAL, ["unknown"])]:
            with self.subTest(notes=notes), self.assertRaises(ValueError):
                scope.panel(case, dict(notes=notes))
        with self.assertRaises(ValueError):
            scope.panel(INITIAL, DETAIL, INITIAL)
