from datetime import datetime
import unittest

import team_dashboard as page
import team_notes


class DashboardTest(unittest.TestCase):
    def test_notes_stay_separate_from_initial_evidence(self):
        data = {"sales_growth_pct": "1.5", "op_growth_pct": "-3", "cfo_yen": "未確認",
                "received_at": "2024-11-15T15:00:00+09:00", "SigChgInC": "連結範囲の重要な変更"}
        row = dict(status="prepared", materials=[dict(field=k, value=v) for k, v in data.items()])
        at = datetime.fromisoformat(data["received_at"])
        signs = dict(F1=1, F2=-1, F5=0)
        self.assertEqual(team_notes.identify(row, at, signs), ["SigChgInC"])
        self.assertNotIn("連結範囲", page.evidence(dict(signs=signs), "F5"))
        self.assertIn("連結範囲", page.note_box(dict(notes=["SigChgInC"])))
        self.assertEqual(team_notes.QUESTIONS.keys(), team_notes.FLAGS.keys())
        with self.assertRaises(ValueError):
            team_notes.identify(row, at, dict(F1=1, F2=-1))
        row["materials"][-1]["value"] = "wrong"
        with self.assertRaises(ValueError):
            team_notes.identify(row, at, signs)

    def test_risk_exclusion_does_not_credit_the_lead_with_a_veto(self):
        case = {"gate": "passed"}
        item = {"再応答": None, "強気": "T3", "リスク": {"確認": "要確認", "注目": "F5"}}
        result = dict(single="S01", lead="留保", rows={"S01": item})
        text = page.reason(result, {"S01": case}, {"S01": dict(notes=["SigChgInC"])})
        for word in ("リスク担当", "連結範囲", "プログラム"):
            self.assertIn(word, text)
        item["リスク"]["確認"] = "追跡可"
        self.assertNotIn("プログラム", page.reason(result, {"S01": case}, {}))

    def test_same_side_but_different_focus(self):
        row = dict(status="compared", varied=True, stable=False,
                   normal=["T2", "T2", "T4"], reverse=["T4", "T2", "T4"])
        repeated = dict(stats={key: dict(rows={"S01": row}) for key in ("bear", "flat")})
        text = page.consistency(repeated, "S01")
        self.assertIn("選んだ根拠が変化", text)
        self.assertNotIn("反証と留保の両方", text)
        row["normal"][0] = "留保"
        self.assertIn("反証と留保の両方", page.consistency(repeated, "S01"))
        self.assertIn("比較対象外", page.consistency(repeated, "S02"))
