from contextlib import redirect_stdout
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from swing.forward import digest
import team_forward_filings as study
from tests.test_light_finance import annual, revision
from tests.test_light_history import CODE, filing
from tests.test_light_results import prior
from tests.test_team_monthly_followup import final

DAY = "2026-05-11"
CLOSE = study.follow.closed(DAY)
EVENING = CLOSE + timedelta(hours=3)
NIGHT = CLOSE + timedelta(hours=10)


def data():
    day = "2026-05-08"
    stamp = "2026-05-09T00:46:00+09:00"
    past = [prior(), annual(), filing(OP="20", FOP="110", CFO="-1", MatChgSub="true")]
    summary = dict(study.statements.summarize(past), code=CODE)
    facts = study.finance.facts(past, summary)
    values = study.origins.comparisons(summary, facts)
    used = dict(zip(study.origins.ROLES, ("F2", "F1", "F3", "F5"), strict=True))
    firm = dict(code=CODE, reviewed=stamp, raw=digest(past), state="prepared", used=used,
                summary=summary, facts=facts, values=values)
    base = dict(cutoff=stamp, rows={"S01": dict(code=CODE)})
    scheduled = [(CLOSE+timedelta(days=i)).date().isoformat() for i in range(5)]
    reg = dict(date=day, scheduled=scheduled, checksum=digest(base), initial=base,
               frozen_at="2026-05-09T02:00:00+09:00")
    source = dict(date=day, cutoff=stamp, registration=reg["checksum"], companies={"S01": firm})
    return source, reg, {"S01": past}


def capture(root, rows, at=EVENING, day=DAY):
    client = Mock()
    client._get.return_value = rows
    study.light_fins.capture(client, root, day, clock=lambda: at)


class FilingTests(unittest.TestCase):
    def setUp(self):
        place = TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = Path(place.name)
        self.info, self.reg, self.past = data()
        self.company = self.info["companies"]["S01"]

    def state(self, at=EVENING, n=1):
        return study.follow_up(self.root, self.reg, self.info, self.past, at)["horizons"][str(n)]

    def one(self, at=EVENING, n=1):
        return self.state(at, n)["companies"]["S01"]

    def test_evening_revision_and_wait(self):
        capture(self.root, [final(OP="60")])
        capture(self.root, [final(OP="5")], NIGHT)
        self.assertEqual(self.state(CLOSE-timedelta(seconds=1))["status"], "future")
        self.assertEqual(self.state(CLOSE)["status"], "not_due")
        self.assertEqual(self.state(EVENING-timedelta(seconds=1))["status"], "waiting")
        self.assertEqual(self.state(NIGHT-timedelta(minutes=30))["status"], "pending")
        before = self.one()["items"]
        self.assertEqual(before["F2"]["current"], 60)
        self.assertFalse(before["F2"]["review"])
        self.assertNotIn("review", before["F1"])
        self.assertEqual(before["F5"]["status"], "read_notes")
        self.assertTrue(before["F3"]["changed"])
        after = self.one(NIGHT)["items"]["F2"]
        self.assertTrue(after["review"])
        self.assertEqual(after["received"], NIGHT.isoformat())
        self.assertEqual(after["prior"], 20)
        self.assertEqual(after["current"], 5)
        self.assertEqual(self.one()["items"], before)

    def test_missing_is_not_no_match(self):
        study.light_fins.record_failure(self.root, DAY, EVENING, "error")
        self.assertEqual(self.state()["status"], "error")
        capture(self.root, [final(Code="12340")], NIGHT)
        self.assertEqual(self.one(NIGHT)["status"], "none")
        self.assertEqual(self.one(NIGHT)["items"]["F2"], dict(status="unpublished"))
        study.light_fins.record_failure(self.root, DAY, NIGHT+timedelta(minutes=1), "empty")
        self.assertEqual(self.state(NIGHT+timedelta(minutes=2))["status"], "empty")

    def test_late_publication_and_no_skipping(self):
        capture(self.root, [final(DiscTime="15:30:01")], NIGHT)
        one = self.one(NIGHT)
        self.assertEqual((one["count"], one["after_close"]), (0, 1))
        for i in (1, 3, 4):
            day = self.reg["scheduled"][i]
            capture(self.root, [final(Code="10000", DiscDate=day)], NIGHT+timedelta(days=i), day)
        last = NIGHT+timedelta(days=4)
        self.assertNotIn("companies", self.state(last, 5))
        self.assertEqual(self.state(last, 5)["incomplete"], "2026-05-13")
        capture(self.root, [final(DiscDate="2026-05-13", DiscNo="101", OP="2")],
                NIGHT+timedelta(days=2), "2026-05-13")
        five = self.one(last, 5)
        self.assertEqual(five["count"], 2)
        self.assertEqual(five["items"]["F2"]["published"], DAY+"T15:30:01+09:00")
        self.assertFalse(five["items"]["F2"]["review"])

    def test_forecast_only(self):
        self.company["used"]["強気の主張"] = "F4"
        capture(self.root, [revision(DiscDate=DAY, FOP="110")])
        first = self.one()["items"]
        self.assertNotIn("review", first["F1"])
        self.assertEqual(first["F1"]["status"], "unpublished")
        self.assertEqual(first["F4"]["prior"], 110)
        self.assertFalse(first["F4"]["review"])
        capture(self.root, [revision(DiscDate=DAY, FOP="99")], NIGHT)
        self.assertTrue(self.one(NIGHT)["items"]["F4"]["review"])

    def test_identity_incomplete_note_and_ambiguity(self):
        capture(self.root, [final(DiscNo="11")])
        self.assertEqual(self.one()["status"], "conflict")
        capture(self.root, [final(SigChgInC="true")], EVENING+timedelta(minutes=5))
        self.assertEqual(self.one(EVENING+timedelta(minutes=5))["items"]["F2"]["status"], "notes")
        capture(self.root, [final(), final(DiscNo="105")], NIGHT)
        self.assertEqual(self.one(NIGHT)["items"]["F2"]["status"], "ambiguous")
        self.company.update(state="held", reason="no_period", used={})
        self.assertEqual(self.one(NIGHT)["status"], "held")
        self.company["raw"] = "changed"
        with self.assertRaises(ValueError):
            self.one(NIGHT)

    def test_clock_and_command(self):
        capture(self.root, [final(DiscTime="15:30:00")])
        with (patch.object(study.origins, "evaluate", return_value=(self.info, self.reg, self.past)),
              patch.object(study, "root_dir", return_value=self.root),
              patch.object(study.forward, "ledger_path", return_value=Path("ledger")),
              patch.object(study, "datetime") as now, redirect_stdout(StringIO()) as out):
            now.now.return_value = NIGHT
            args = ["--input", "in", "--folder", "run", "--as-of", EVENING.isoformat()]
            self.assertEqual(study.main(args), 0)
            self.assertIn("S01 published", out.getvalue())
            for at in (NIGHT+timedelta(seconds=1), EVENING-timedelta(days=7), NIGHT.replace(tzinfo=None)):
                with self.assertRaises(ValueError):
                    study.main([*args[:-1], at.isoformat()])
