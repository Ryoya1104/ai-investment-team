from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from light_fins import stamp_id
import paper_policy_health as health
from swing.record_store import save_once
from tests.test_paper_policy_forward import book, forward, prepare


class RunTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.args, self.days, _, _ = prepare(Path(tmp.name))
        self.args.sha = forward.run(self.args, book.moment(self.days[0], 22))["sha"]
        self.args.runs = True

    def add(self, at, status="ok", finish=None, target=1):
        day = at.date().isoformat()
        folder = self.args.root/"runs"/stamp_id(at)
        base = dict(date=day, started=at.isoformat())
        save_once(folder/"start", day, base, indent=2)
        if status is not None:
            event = dict(kind="links", date=self.days[target], status="checked", reviewed=at.isoformat())
            run = dict(base, finished=(finish or at).isoformat(), events=[event],
                       target_days=[event["date"]], status=status)
            save_once(folder, day, run, indent=2)
        return folder

    def test_recovery_is_not_confirmation(self):
        self.add(book.moment(self.days[1], 21), None)
        self.add(book.moment(self.days[1], 22), "error")
        self.add(book.moment(self.days[2], 7))
        with patch("light_study.market", side_effect=AssertionError):
            r = health.inspect(self.args, book.moment(self.days[2], 8))
        self.assertEqual(r["runs"][self.days[1]], dict(attempts=3, incomplete=1, errors=1, state="recovered"))
        self.assertEqual(r["recorded"], 0)
        self.assertEqual(r["status"], "waiting")

    def test_deadline_inclusive_for_misses_and_inflight(self):
        self.add(book.moment(self.days[2], 8), finish=book.moment(self.days[2], 9))
        self.add(book.moment(self.days[2], 9))
        r = health.inspect(self.args, book.moment(self.days[3], 9))
        self.assertEqual(r["runs"][self.days[1]]["state"], "unconfirmed")
        self.assertEqual(r["runs"][self.days[1]]["attempts"], 1)
        self.assertEqual(r["runs"][self.days[2]]["state"], "missing")

    def test_finished_later_and_different_target(self):
        self.add(book.moment(self.days[1], 21), finish=book.moment(self.days[1], 22))
        self.add(book.moment(self.days[1], 20, 20), target=0)
        r = health.inspect(self.args, book.moment(self.days[1], 21))
        self.assertEqual(r["runs"][self.days[1]]["incomplete"], 1)
        self.assertEqual(r["runs"][self.days[1]]["state"], "unconfirmed")
        self.args.runs = False
        self.assertNotIn("runs", health.inspect(self.args, book.moment(self.days[1], 21)))
