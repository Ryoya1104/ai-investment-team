import unittest
from copy import deepcopy

import team_transition as step
from tests.test_team_forward import clock, trial, market_days


class TransitionTest(unittest.TestCase):
    def setUp(self):
        self.reg = step.team_forward.registration(trial(), market_days(), clock().isoformat())
        day = self.reg["scheduled"][0]
        self.price = dict(date=self.reg["date"], first=day, last=day, horizon=1, status="measured",
                          companies={"S01": {}, "S02": {}}, registration=self.reg["checksum"], audit="a")
        self.study = dict(date=day, audit_sha256="a", model_calls=0, labels=dict(S01="56780", S02="100A0"),
                          candidates=[dict(code=c, selected=c != "44440") for c in ("56780", "44440", "100A0")])

    def test_labels_are_daily_and_a_code_can_move(self):
        old = deepcopy(self.reg)
        now = step.compare(self.reg, self.price, self.study)
        self.assertEqual(now, dict(state="ready", same={"S02": "S01"}, retired=["S01"], new=["S02"],
                                   reassigned=["S01", "S02"]))
        self.assertEqual(old, self.reg)

    def test_not_due_late_missing_or_no_candidates(self):
        for state in ("not_due", "awaiting_data"):
            row = dict(status=state, last=self.price["last"])
            self.assertEqual(step.compare(self.reg, row, None), dict(state=state))
            with self.assertRaises(ValueError):
                step.compare(self.reg, row, self.study)
        self.assertEqual(step.compare(self.reg, self.price, None), dict(state="awaiting_study"))
        new = dict(self.study, labels={}, candidates=[])
        result = step.compare(self.reg, self.price, new)
        self.assertEqual(result["state"], "no_candidates")
        self.assertEqual(result["retired"], ["S01", "S02"])

    def test_reject_mixed_date_labels_and_registration(self):
        for change in (dict(date="2024-08-02"), dict(model_calls=1), dict(audit_sha256="b"), dict(candidates=[]),
                       dict(labels=dict(S01="56780", S02="56780")), dict(labels=dict(S01="13060")),
                       dict(labels=dict(wrong="56780"))):
            with self.assertRaises(ValueError):
                step.compare(self.reg, self.price, dict(self.study, **change))
        for change in (dict(date="wrong"), dict(companies={}), dict(registration="wrong"),
                       dict(first="2024-08-02"), dict(last="2024-08-02"), dict(horizon=5)):
            with self.assertRaises(ValueError):
                step.compare(self.reg, dict(self.price, **change), self.study)
