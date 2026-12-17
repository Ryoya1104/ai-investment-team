from copy import deepcopy
from datetime import datetime
import unittest

from swing.forward import digest
import team_change_view as view
import team_debate_view as page
from tests.test_team_question_changes import simulate


def example():
    data, jobs, result = simulate()
    reg = dict(date="2026-05-18", deadline="2026-05-19T09:00:00+09:00")
    last = "2026-05-19T08:59:59+09:00"
    spec = dict(date=reg["date"], subjects=digest(data), instructions=digest(view.changes.GUIDE))
    logs = [dict(actor=a, name=n, request=digest(job), finished=last, status="completed")
            for (a, n), job in jobs.items()]
    return reg, spec, data, dict(result, logs=logs, date=reg["date"], protocol=digest(spec)), datetime.fromisoformat(last)


class ChangeViewTests(unittest.TestCase):
    def test_display_weights_and_check_sides(self):
        args = example()
        data, result = args[2:4]
        original = deepcopy(args)
        self.assertIn("寄り付き前", page.verify_limits(*args, method=view.changes))
        summary = view.overview(result)
        self.assertIn("1社 × 2役の2件", summary)
        self.assertIn("重み・決め手の両方が一致したのは<b>2件", summary)
        self.assertIn("変動しなかったのは1件", summary)
        self.assertIn("異なった1社では、2件中2件", summary)
        text = view.company("S01", data, result)
        self.assertEqual(text.count("相手の重み・決め手が一致"), 2)
        self.assertIn("相手の回答の有無で「決め手」に差", text)
        self.assertIn("終値が今回突破した高値以下に戻る", text)
        self.assertIn("25日線が75日線を上回る", text)
        self.assertIn("再検討後に両役が異なる点", text)
        self.assertEqual(args, original)

    def test_echo_does_not_demonstrate_reading(self):
        data, _, result = simulate()
        rounds = result["rounds"]
        initial = rounds["alone"]["original"]["S01"]
        for actor in view.ROLES:
            for key in ("重く見る変化", "決め手"):
                rounds["alone"][actor]["S01"][key] = initial[key]
            both = rounds["exchange"][actor]["S01"]
            both["相手が重く見る変化"] = initial["重く見る変化"]
            both["相手の決め手"] = initial["決め手"]
        self.assertEqual(view.changes.counts(data, rounds)["read"], 2)
        self.assertIn("区別できたかは未判定", view.attribution(rounds))
        self.assertIn("初回は自分も同じ", view.company("S01", data, result))

    def test_same_conclusion_different_reasons(self):
        _, _, result = simulate()
        last = result["rounds"]["exchange"]
        a, b = [last[role]["S01"] for role in view.ROLES]
        for key in view.changes.FIELDS[:3]:
            b[key] = a[key]
        self.assertEqual(view.opinions("S01", result)[0], "再検討後に両役が異なる点　決め手")
        b["決め手"] = a["決め手"]
        self.assertEqual(view.opinions("S01", result)[0], "再検討後の両役は4項目とも同じ")

    def test_incorrect_reading_before_and_after_and_escaping(self):
        data, _, result = simulate()
        data["S01"]["弱点だけ反転"][0] = "<b>資料</b>"
        rounds = result["rounds"]
        rounds["reverse"]["original"]["S01"]["相手の決め手"] = view.changes.WHY[0]
        rounds["exchange"]["peer"]["S01"]["相手が重く見る変化"] = view.changes.ABSENT
        self.assertIn('2件中0件', view.attribution(rounds))
        body = view.company("S01", data, result)
        self.assertIn("未提示の回答を推測", body)
        self.assertIn("相手の回答と不一致", body)
        self.assertIn("&lt;b&gt;資料", body)
        data["S01"]["主張だけ崩れる"] = []
        with self.assertRaises(ValueError):
            view.company("S01", data, result)

    def test_wrong_model_request_stage_aggregation_or_date(self):
        for change in (lambda r: r["counts"].update(read=0),
                       lambda r: r["logs"][-1].update(name="self"),
                       lambda r: r["logs"][3].update(actor="original"),
                       lambda r: r["logs"][-1].update(finished="2026-05-19T09:00:01+09:00"),
                       lambda r: r["logs"][1].update(request="different")):
            args = example()
            change(args[3])
            with self.assertRaises(ValueError):
                page.verify_limits(*args, method=view.changes)
