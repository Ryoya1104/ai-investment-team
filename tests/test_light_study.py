import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import light_day
import light_roster
import light_study
from tests.test_light_schedule import Demo


class StudyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.api = Demo()
        self.day = self.api.now.date().isoformat()
        self.path = self.root / "study" / f"{self.day}.json"
        self.clock = lambda: self.api.now
        self.calendar = self.api._get("/markets/calendar", {
            "from": (self.api.now.date() - timedelta(days=249)).isoformat(), "to": self.day})

    def collect(self):
        light_day.collect(self.api, self.root, clock=self.clock, min_stocks=30)
        light_roster.audit(self.api, self.root, self.day, self.calendar, self.clock, 30)

    def prepare(self):
        return light_study.prepare(self.root, self.day, self.clock)

    def test_same_candidates_no_send_no_overwrite(self):
        self.collect()
        original = (self.root / "research" / self.path.name).read_bytes()
        ordinary = json.loads(original)
        with patch("urllib.request.urlopen") as network:
            study = self.prepare()
            before = self.path.read_bytes()
            self.api.now += timedelta(days=1)
            self.assertEqual(study, self.prepare())
            self.assertEqual(self.path.read_bytes(), before)
            network.assert_not_called()
        self.assertEqual((study["stage"], study["model_calls"]), ("comparison_only", 0))
        self.assertEqual([c["code"] for c in study["candidates"]],
                         [c["code"] for c in ordinary["record"]["candidates"]])
        self.assertEqual({t["code"] for t in study["tasks"]}, set(study["labels"].values()))
        self.assertEqual((self.root / "research" / self.path.name).read_bytes(), original)
        self.path.write_bytes(before.replace(b'"model_calls": 0', b'"model_calls": 1'))
        with self.assertRaises(ValueError):
            self.prepare()

    def test_damaged_inputs_block_initial_creation(self):
        self.collect()
        for folder in ("roster", "bars", "coverage"):
            file = next((self.root / folder).glob("*.json"))
            data = file.read_bytes()
            file.write_bytes(data + b" ")
            with self.subTest(folder=folder), self.assertRaises(ValueError):
                self.prepare()
            self.assertFalse(self.path.exists())
            file.write_bytes(data)
        file = self.root / "audit" / self.path.name
        data = json.loads(file.read_bytes())
        data["unresolved"] = {self.day: ["12340"]}
        file.write_text(json.dumps(data), encoding="utf8")
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(self.path.exists())

    def test_empty_and_prelisting_removed_no_fill_and_no_benchmark_candidate(self):
        get = self.api._get
        days = sorted(self.api.dates)
        codes = list(self.api.market)

        def altered(path, params):
            rows = get(path, params)
            if path.endswith("/daily") and params["date"] == days[1]:
                rows[1].update(dict.fromkeys(light_day.FIELDS))
            if path.startswith("/equities/") and params["date"] == days[0]:
                rows.pop(0)
            return rows

        with patch.object(self.api, "_get", side_effect=altered):
            light_day.collect(self.api, self.root, clock=self.clock, min_stocks=29)
            light_roster.audit(self.api, self.root, self.day, self.calendar, self.clock, 29)
        audit, coverage, _ = light_study.inputs(self.root, self.day)
        series, _ = light_study.market(self.root, self.day, audit, coverage)
        self.assertEqual(set(series), set(codes[2:]))
        self.assertTrue(all(len(rows) == 150 for rows in series.values()))
        self.assertNotIn(light_day.BENCHMARK_CODE, [c["code"] for c in self.prepare()["candidates"]])
