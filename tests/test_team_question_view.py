from copy import deepcopy
from datetime import datetime
import unittest

from swing.forward import digest
import team_question_view as page
from tests.test_team_reply_questions import fixture, run


def sample():
    day = "2026-05-18"
    finished = "2026-05-19T05:00:00+09:00"
    when = "2026-05-19T06:00:00+09:00"
    now = datetime.fromisoformat(when)
    tasks, subjects, result = run()
    _, rows = fixture()
    ref = dict(date=day, daily={day: dict(rows=rows)}, mode="supplement")
    reg = dict(date=day, initial=dict(rows=rows), checksum=digest(rows))
    record = dict(finished=finished, source="hash", registration=reg["checksum"], models=["a", "b"])
    spec = dict(mode=ref["mode"], date=day, subjects=digest(subjects), source=record["source"],
                models=record["models"], baseline=digest(ref))
    logs = [dict(started=when, finished=when, name=s, actor=a, request=digest(t), status="completed")
            for (a, s), t in tasks.items()]
    return spec, subjects, dict(result, logs=logs, protocol=digest(spec), date=day), ref, reg, record, now


class MutualViewTests(unittest.TestCase):
    def test_question_and_answer_not_reversed(self):
        data, rows = fixture()
        args = sample()
        self.assertIn("計12回", page.verify(*args))
        text = page.discussion("S01", rows["S01"], data["cases"]["S01"], args[1]["S01"], args[2]["rounds"])
        left, right = text.split('data-role="peer"')
        for part, actor, other in ((left, "original", "peer"), (right, "peer", "original")):
            self.assertIn(args[2]["rounds"]["alone"][actor]["S01"]["相手への問い"], part)
            self.assertIn(args[2]["rounds"]["answer"][other]["S01"]["問いへの回答"], part)
        self.assertIn("3項目とも同じ", left)
        self.assertIn("見方に差", right)
        self.assertIn("反論候補に含めていません", text)
        self.assertNotIn("T1", text)

    def test_time_subject_and_role(self):
        for change in (lambda t: t[2]["logs"][2].update(actor="peer"),
                       lambda t: t[2]["logs"][0].update(started="2026-05-19T04:00:00+09:00"),
                       lambda t: t[2]["logs"][-1].update(finished="2026-05-19T06:00:01+09:00"),
                       lambda t: t[2]["logs"][-1].update(request="other"),
                       lambda t: t[5].update(source="different"),
                       lambda t: t[5].update(frozen_at=t[5]["finished"]),
                       lambda t: t[2]["rounds"]["answer"]["original"].clear()):
            args = deepcopy(sample())
            change(args)
            with self.assertRaises(ValueError):
                page.verify(*args)

    def test_no_support_and_nonparticipant(self):
        self.assertEqual(page.display(object(), None, None, None), ({}, ""))
        tasks, subjects, result = run()
        turns = result["rounds"]
        turns["repeat"]["original"]["S01"]["見方"] = page.trial.DEFEND+"T3"
        pane, rows = page.pair("original", "peer", "S01", subjects["S01"], turns)
        self.assertIn("安定していません", pane)
        self.assertEqual(len(rows), 6)
        self.assertIn("25日線", rows[1][1])
        turns["answer"]["peer"]["S01"]["問いへの回答"] = "別の問い"
        with self.assertRaises(ValueError):
            page.pair("original", "peer", "S01", subjects["S01"], turns)
