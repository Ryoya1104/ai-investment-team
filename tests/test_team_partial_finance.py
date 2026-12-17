from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_partial_finance as statement
from tests.test_team_monthly_filings import CODE, filing, filings, prior, sample, snapshot

DAY = "2026-03-06"


def source(then=None, now=None):
    raw = [dict(prior(), **(then or {})), filing(**(now or {}))]
    return filings.enrich(sample(), {CODE: snapshot(raw)}, "fixture")


def details(then=None, now=None):
    return statement.calculate(source(then, now))["daily"][DAY]["S01"]


class PartialTests(unittest.TestCase):
    def test_signed_values_and_zero_are_not_missing(self):
        for old, current, word in [
                (-5, -2, "縮小"), (-2, -2, "同額"), (-1, -2, "拡大"), (-1, 0, "ゼロ"),
                (-1, 1, "黒字へ転換"), (1, 0, "ゼロ"), (1, -1, "赤字へ転換"),
                (2, 1, "減少"), (2, 2, "横ばい"), (2, 3, "増加"),
                (0, -1, "赤字"), (0, 0, "ゼロ"), (0, 1, "黒字")]:
            row = statement.compare("OP", old, current)
            self.assertIn(word, row["fact"])
            self.assertEqual(row["state"], "observed")
            self.assertNotIn("%", row["fact"])
        for which in ("Sales", "OP"):
            for bad in (True, 0.1, "100"):
                with self.assertRaises(ValueError):
                    statement.compare(which, 1, bad)
            for a, b, k in [(None, 0, "前年同期"), (0, None, "当期"), (None, None, "両期")]:
                self.assertIn(k, statement.compare(which, a, b)["fact"])

    def test_missing_one_still_observes_other(self):
        for key, other in (("Sales", "OP"), ("OP", "Sales")):
            row = details(now={key: ""})
            self.assertEqual(row["state"], "partial")
            self.assertEqual(row["measures"][other]["state"], "observed")
            self.assertEqual(row["measures"][key]["state"], "missing")
        self.assertEqual(details()["state"], "prepared")
        data = details(dict(OP="-40", SigChgInC="true"), dict(OP="-9", ChgByASRev="true"))
        self.assertEqual(data["state"], "partial")
        entry = statement.statements(data)
        self.assertIn("赤字が縮小", entry["OP"])
        self.assertIn("増加", entry["Sales"])
        self.assertEqual(entry["当期の注記"], [statement.results.FLAGS["ChgByASRev"]])
        self.assertEqual(entry["前年同期の注記"], [statement.results.FLAGS["SigChgInC"]])
        self.assertNotRegex(json.dumps(entry, ensure_ascii=False), "[0-9]")

    def test_no_comparison_on_mismatch(self):
        row = details(now=dict(RetroRst="true"))
        self.assertEqual((row["state"], row["reason"]), ("held", "restated"))
        with self.assertRaises(ValueError):
            statement.statements(row)
        row = details(dict(DocType=prior()["DocType"].replace("_JP", "_IFRS")))
        self.assertEqual(row["reason"], "basis_changed")

    def test_dates_notes_and_calculation_must_match(self):
        original = source()["packets"][DAY]["evidence"]["S01"]
        for key, value in [("DiscDate", "2026-03-06"), ("CurPerEn", "2025-05-03"),
                           ("flags", ["unknown"]), ("flags", ["ChgAcEst"]*2),
                           ("OP", 123), ("DocType", "statement")]:
            changed = deepcopy(original)
            current = changed["summary"]["current"]
            current[key] = value
            if key == "DiscDate":
                current["DiscTime"] = "15:30:01"
            with self.assertRaises(ValueError, msg=key):
                statement.company(DAY, CODE, changed)
        for record in [dict(original, reason="growth_unavailable"), dict(original, received="2020-01-01T00:00:00+09:00")]:
            with self.assertRaises(ValueError):
                statement.company(DAY, CODE, record)
        with self.assertRaises(ValueError):
            statement.company(DAY, "other", original)

    def test_digest_day_and_source(self):
        for key in ("digest", "day", "missing", "company"):
            entry = source()
            packet = entry["packets"][DAY]
            if key == "day":
                packet["date"] = "2026-02-02"
            elif key == "company":
                packet["rows"]["S01"]["code"] = "00000"
            elif key == "missing":
                packet["rows"]["S01"]["research"]["missing"]["fundamental"] = "growth_unavailable"
            entry.pop("checksum")
            entry["checksum"] = digest(entry) if key != "digest" else ""
            with self.assertRaises(ValueError):
                statement.calculate(entry)

    def test_save_and_check(self):
        data = source(dict(OP="-20"), dict(OP="15"))
        initial = digest(data)
        with (TemporaryDirectory() as tmp, redirect_stdout(StringIO()),
              patch.object(filings, "locations", return_value=(Path(tmp), Path(tmp))),
              patch.object(filings.trials, "load", return_value=(sample(), {}, {})),
              patch.object(filings, "restore", return_value=data)):
            argv = ["--as-of", DAY, "--from-month", "2026-02-01", "--snapshot", "2026-11-12",
                    "--folder", tmp, "--archive", tmp]
            self.assertEqual(statement.main(argv+["--save"]), 0)
            self.assertEqual(statement.main(argv), 0)
            self.assertEqual(digest(data), initial)
            self.assertEqual(statement.restore(Path(tmp), data)["profit"], {"営業赤字から黒字へ転換": 2})
            with self.assertRaises(ValueError):
                statement.restore(Path(tmp), source())
