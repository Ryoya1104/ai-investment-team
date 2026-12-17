from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_filing_origins as origin
from tests.test_team_input_windows import fixture


def registration(root, source):
    plans = origin.calendar.inspect(root, source)
    rows = {}
    for label, p in plans.items():
        key = "F1" if label == "S01" else "T2"
        rows[label] = dict(code=p["code"], claim=key, single=dict(根拠=key),
                           lead=dict(根拠="F2" if label == "S01" else "T2"), risk=dict(注目="仮条件"))
    day = source["date"]
    run = origin.calendar.saved_run(root, source)
    link = run["events"][-1]
    record = origin.light_links.read(root, day, link["reviewed"], link["sha256"])
    initial = dict(rows=rows, date=day, source=digest(source),
                   study=record["study_sha256"], cutoff=source["report"]["cutoff"])
    return dict(date=day, initial=initial, checksum=digest(initial))


class OriginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        place = TemporaryDirectory()
        cls.addClassCleanup(place.cleanup)
        cls.root = Path(place.name)
        cls.paths, _ = fixture(cls.root)
        cls.sources = [origin.team_inputs.load(f) for f in cls.paths]
        cls.regs = [registration(cls.root, s) for s in cls.sources]

    def test_same_document_different_receipts(self):
        for i, expected in enumerate(["25.00", "-25.00"]):
            audit, rows = origin.origins(self.root, self.sources[i], self.regs[i])
            first = audit["companies"]["S01"]
            item = first["values"]["F2"]
            self.assertEqual(item["pct"], expected)
            self.assertEqual(first["used"], {"強気の主張": "F1", "統括": "F2", "単独": "F1"})
            self.assertEqual(first["raw"], digest(rows["S01"]))
            self.assertEqual(first["values"]["F3"]["sign"], 1)
            self.assertLessEqual(first["current"], first["received"])
            second = audit["companies"]["S02"]
            self.assertEqual((second["reason"], second["values"], second["used"]), ("no_period", {}, {}))
        with self.assertRaises(ValueError):
            origin.origins(self.root, self.sources[0], self.regs[1])

    def test_usage(self):
        row = self.regs[0]["initial"]["rows"]["S01"]
        for altered in (dict(row, claim="F2"), dict(row, risk=dict(注目="F5")), dict(row, claim="F9")):
            with self.assertRaises(ValueError):
                origin.usage(altered, dict(F1=1, F2=-1))
        self.assertEqual(origin.usage(dict(row, risk=dict(注目="F5")), dict(F1=1, F2=0, F5=0))["リスクの注目"], "F5")

    def test_wrong_value_or_context(self):
        audit, rows = origin.origins(self.root, self.sources[0], self.regs[0])
        existing = audit["companies"]["S01"]
        day, at = audit["date"], datetime.fromisoformat(audit["cutoff"])
        initial = self.regs[0]["initial"]["rows"]["S01"]
        raw = self.sources[0]["report"]["rows"]["S01"]["research"]
        old = existing["summary"]
        stored = origin.light_packet.fundamental(old, existing["facts"], "observed")
        for k in ("amount", "day", "prior", "code", "received", "signals", "material"):
            current, history, signals, direct = deepcopy((old, rows["S01"], raw, stored))
            if k == "amount":
                current["current"]["OP"] += 1
            if k == "day":
                history[0]["DiscDate"] = "2030-01-01"
            if k == "prior":
                current["previous"]["OP"] = 99
            if k == "code":
                history[0]["Code"] = "00000"
            if k == "received":
                current["received"] = (at+timedelta(minutes=1)).isoformat()
            if k == "signals":
                signals["signals"]["F2"] = -1
            if k == "material":
                direct["materials"].pop()
            with self.subTest(k=k), self.assertRaises(ValueError):
                origin.company(day, at, "observed", current, history, direct, signals, initial)

    def test_forecast_and_note(self):
        view, _ = origin.origins(self.root, self.sources[1], self.regs[1])
        first = view["companies"]["S01"]
        entry = deepcopy(first["summary"])
        entry["current"]["flags"] = ["SigChgInC"]
        outlook = dict(previous=dict(op=60, source=entry["previous"]), source=entry["current"],
                       end="2024-12-31", op=40, delta=-20)
        facts = dict(first["facts"], outlook=outlook)
        measures = origin.comparisons(entry, facts)
        self.assertEqual(measures["F4"]["sign"], -1)
        self.assertEqual(measures["F5"]["flags"], ["SigChgInC"])
        outlook["delta"] = 5
        with self.assertRaises(ValueError):
            origin.comparisons(entry, facts)

    def test_offline_registration(self):
        source = self.regs[0]
        with (patch.object(origin, "root_dir", return_value=self.root),
              patch.object(origin.forward, "ledger_path", return_value=self.root),
              patch.object(origin.forward, "initial", return_value=source["initial"]),
              patch.object(origin.forward, "load", return_value=source) as saved,
              patch("urllib.request.urlopen") as web, redirect_stdout(StringIO()) as log):
            self.assertEqual(origin.main(["--input", str(self.paths[0]), "--folder", "day"]), 0)
            self.assertIn("決算の参照", log.getvalue())
            saved.return_value = self.regs[1]
            with self.assertRaises(ValueError):
                origin.evaluate(self.root, self.root, self.paths[0], None)
            web.assert_not_called()
