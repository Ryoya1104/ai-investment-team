from datetime import timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import paper_policy_health as health
from tests.test_paper_policy_forward import book, forward, prepare, populate


class HealthTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.args, self.days, self.api, self.prior = prepare(self.base)
        self.args.sha = forward.run(self.args, book.moment(self.days[0], 22))["sha"]

    def check(self, i, hour, minute=0):
        now = book.moment(self.days[i], hour, minute).astimezone(timezone.utc)
        return health.inspect(self.args, now)

    def test_windows_and_deadlines(self):
        self.assertEqual(self.check(1, 20, 14)["counts"], {"upcoming": 20})
        self.assertEqual(self.check(1, 20, 15)["counts"]["waiting"], 1)
        self.assertEqual(self.check(2, 8, 59)["counts"]["waiting"], 1)
        self.assertEqual(self.check(2, 9)["overdue"], [self.days[1]])
        self.assertEqual(self.check(-1, 8, 59)["counts"], {"overdue": 19, "waiting": 1})
        self.assertEqual(self.check(-1, 9)["overdue"], self.days[1:-1])
        self.assertEqual(self.args.action, "lock")

    def test_late_and_unreviewed_are_not_missing_dates(self):
        prior = self.prior
        for i, at in [(1, book.moment(self.days[2], 9)), (2, book.moment(self.days[2], 21))]:
            prior = book.commit(self.args.home, prior, self.days[i], self.days[i+1],
                                book.balance(300000), at, "架空", firms={"S01": {}},
                                alternatives=prior["alternatives"])
        result = self.check(4, 10)
        self.assertEqual(result["expired"], [self.days[1]])
        self.assertEqual(result["missing_answers"], [self.days[2]])
        self.assertEqual(result["overdue"], [self.days[3]])
        self.assertEqual(result["audit_issues"], self.days[1:3])
        self.assertNotIn("S01", str(result))

    def test_no_scoring_or_prices_and_broken_audit(self):
        populate(self.args, self.days, self.api, self.prior)
        def snapshot():
            return {p:p.stat().st_mtime_ns for p in self.base.rglob("*")}
        before = snapshot()
        with patch("light_study.market", side_effect=AssertionError), patch.object(
                forward, "evaluate", side_effect=AssertionError):
            report = self.check(-2, 22)
            self.assertEqual(report["status"], "ready")
            self.assertEqual(report["counts"], {"recorded": 20})
            self.assertEqual(before, snapshot())
            (self.args.root/"audit"/(self.days[4]+".json")).write_text("{}")
            damaged = self.check(-2, 22)
            self.assertEqual(damaged["audit_issues"], [self.days[4]])
            self.assertEqual(damaged["status"], "attention")

    def test_wrong_plan_or_code(self):
        with patch.object(self.args, "sha", "0"*64), self.assertRaises(ValueError):
            self.check(2, 9)
        with patch.object(forward, "sources", return_value={}), self.assertRaises(ValueError):
            self.check(2, 9)
