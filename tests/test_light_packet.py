import copy
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import light_earnings_view
import light_fins
import light_history
import light_links
import light_packet as packet
from swing.analyst import REQUIRED
from swing.forward import digest
from swing.record_store import save_once
from tests.test_light_finance import annual
from tests.test_light_history import DAY, CODE, START, filing
from tests.test_light_results import prior


class PacketTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.at = START + timedelta(hours=2)
        self.clock = lambda: self.at
        self.api = Mock()
        audit = patch("light_study.inputs", return_value=(None, None, "audit"))
        audit.start()
        self.addCleanup(audit.stop)
        self.study = dict(date=DAY, created=START.isoformat(), stage="comparison_only", audit_sha256="audit",
                          candidates=[dict(code=CODE, name="あいう製造", selected=True),
                                      dict(code="12000", name="上限外工業", selected=False)],
                          labels={"S01": CODE}, tasks=[
                              dict(label="S01", code=CODE, ai=role, prompt="old version",
                                   materials=[packet.field("P", field, "500") for field in REQUIRED[role]])
                              for role in packet.PRICE])

    def store(self):
        save_once(self.root / "study", DAY, dict(self.study, checksum=digest(self.study)), indent=2)

    def record(self, *rows, daily=True):
        if daily:
            self.api._get.return_value = [filing(Code="50000", DiscDate=DAY)]
            light_fins.capture(self.api, self.root, DAY, clock=self.clock)
        self.api._get.return_value = list(rows)
        light_history.capture(self.api, self.root, DAY, CODE, clock=self.clock)
        return light_links.freeze(self.root, DAY, self.clock)

    def prepare(self, record):
        return packet.freeze(self.root, DAY, record["reviewed"], digest(record))

    def test_night_forecast_changes_and_damaged_evening(self):
        self.store()
        self.prepare(self.record(prior(), filing(FOP="60")))
        self.at += timedelta(hours=6)
        data = self.prepare(self.record(prior(), filing(FOP="85")))
        delta = packet.material_changes(self.root, data)["S01"]
        self.assertEqual(delta["fields"], [(("Forecast", "annual_op_forecast_yen"), "60", "85")])
        render = lambda: light_earnings_view.morning(self.root, data, self.study, {CODE: "<ABC>"})
        self.assertIn("通期営業利益予想（円） 60 → 85", render())
        self.assertIn("&lt;ABC&gt;", render())
        min((self.root / "packets").rglob("*.json")).write_bytes(b"{}")
        self.assertIn("比較を保留", render())

    def test_night_receipt_and_held_are_distinct(self):
        for first, last, expected in [(True, True, "same"), (True, False, "lost"),
                                      (False, True, "ready"), (False, False, "held")]:
            with self.subTest(status=expected), tempfile.TemporaryDirectory() as folder:
                self.root = Path(folder)
                self.at = START + timedelta(hours=2)
                self.store()
                self.prepare(self.record(*([filing(), prior()] if first else [filing()])))
                self.at += timedelta(hours=6)
                data = self.prepare(self.record(*([filing(), prior()] if last else [filing()])))
                self.assertEqual(packet.material_changes(self.root, data)["S01"]["status"], expected)

    def test_same_inputs_and_local_prompts_only(self):
        self.store()
        record = self.record(prior(), annual(), filing(OP="10", CFO="109", EqAR=".4", FOP="60",
                                                      SigChgInC="true"))
        with patch("urllib.request.urlopen") as network:
            data = self.prepare(record)
            self.assertEqual(self.prepare(record), data)
            self.assertEqual(packet.read(self.root, DAY, record["reviewed"], digest(record), digest(data)), data)
            self.assertEqual(packet.counts(data), {"trend": 1, "breakout": 1, "fundamental": 1})
            self.assertEqual(data["inputs"]["excluded"], 1)
            self.assertNotIn(CODE, str(data["inputs"]))
            self.assertNotIn("あいう製造", str(data))
            self.assertEqual(data["model_calls"], 0)
            self.assertEqual(packet.verify(data), data["rows_sha256"])
            for method in packet.METHODS:
                groups = packet.groups(data, method)
                self.assertEqual(sum(map(len, groups.values())), 3)
                self.assertEqual({r["decision_time"] for g in groups.values() for r in g}, {self.at.isoformat()})
            task = packet.groups(data, "team")["S01/fundamental"][0]
            text = packet.prompt(task)
            self.assertIn("F1 | op_growth_pct | -16.67", text)
            self.assertIn("F3 | roe_pct | 12.50", text)
            self.assertIn("F4 | equity_ratio_pct | 未確認", text)
            self.assertIn("F5 | cfo_yen | 109", text)
            self.assertIn("連結範囲の重要な変更", text)
            self.assertIn("Forecast | annual_op_forecast_yen | 60", text)
            self.assertNotIn("old version", text)
            self.assertNotIn("sma_short", text)
            network.assert_not_called()

    def test_unavailable_roles_remain_in_all_methods(self):
        self.study["tasks"].pop()
        self.store()
        record = self.record(filing())
        data = self.prepare(record)
        for method in packet.METHODS:
            items = [r for g in packet.groups(data, method).values() for r in g]
            held = [r for r in items if r["status"] == "held"]
            self.assertEqual({r["reason"] for r in held}, {"price_unavailable", "no_period"})
            with self.assertRaises(ValueError):
                packet.prompt(held[0])
        self.assertIn("news", data["inputs"]["unavailable_roles"])

    def test_daily_unverified_and_incomplete_growth(self):
        self.store()
        early = self.prepare(self.record(prior(), filing(), daily=False))
        self.assertEqual(early["inputs"]["candidates"]["S01"]["fundamental"]["reason"], "day_unconfirmed")
        self.at += timedelta(minutes=5)
        data = self.prepare(self.record(prior(OP="0"), filing()))
        self.assertEqual(data["inputs"]["candidates"]["S01"]["fundamental"]["reason"], "growth_unavailable")
        self.assertEqual(len(list((self.root / "packets").rglob("*.json"))), 2)

    def test_reject_duplicate_or_changed_price_inputs(self):
        bad = copy.deepcopy(self.study)
        bad["tasks"][0]["code"] = "12000"
        with self.assertRaises(ValueError):
            packet.stock_materials(bad)
        self.study["tasks"].append(self.study["tasks"][0])
        self.store()
        record = self.record(prior(), filing())
        with self.assertRaises(ValueError):
            self.prepare(record)
        invalid = packet.field("F1", "op_growth_pct", "<fake>")
        with self.assertRaises(ValueError):
            packet.check_fields("fundamental", [invalid])

    def test_changed_source_changed_input_or_different_time(self):
        self.store()
        first = self.record(prior(), filing())
        data = self.prepare(first)
        edited = copy.deepcopy(data)
        edited["inputs"]["candidates"]["S01"].pop("trend")
        with self.assertRaises(ValueError):
            packet.groups(edited, "single")
        self.at += timedelta(hours=6)
        second = self.record(prior(), filing(OP="120"))
        with self.assertRaises(ValueError):
            packet.read(self.root, DAY, first["reviewed"], digest(second), digest(data))
        self.assertEqual(packet.read(self.root, DAY, first["reviewed"], digest(first), digest(data)), data)
        path = next((self.root / "packets").rglob("*.json"))
        path.write_bytes(b"{}")
        with self.assertRaises((KeyError, ValueError)):
            packet.read(self.root, DAY, first["reviewed"], digest(first), digest(data))
