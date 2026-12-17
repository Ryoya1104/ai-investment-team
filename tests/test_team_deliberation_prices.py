from copy import deepcopy
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_deliberation_prices as view
import team_deliberation_forward as guard
from tests.test_team_deliberation_forward import example


def study(revised=True, topics=True):
    args, snapshot, _ = example(revised=revised, topics=topics)
    reg, _, _, _, result, _ = args
    info = guard.prepare(*args)
    if not revised:
        info = guard.team_controls.checked(reg, info, info["finished"])
    reg["scheduled"] = [f"2024-04-{i:02d}" for i in range(10, 30)]
    base = reg["initial"]
    base.update(single="留保", lead="留保")
    base["rows"]["S01"].update(single={"評価": "追跡"}, lead={"評価": "追跡" if revised else "慎重"})
    return reg, info, False, result, snapshot


def reports(reg, price=5.):
    names = view.prices.groups(reg["initial"])
    values = {"S01": price}
    groups = {k: view.prices.aggregate(v, values, 3.) for k, v in names.items()}
    row = dict(first=reg["scheduled"][0], last=reg["scheduled"][0], date=reg["date"],
               registration=reg["checksum"], horizon=1, benchmark_pct=3., groups=groups,
               companies=dict(S01=groups["all"]), status="partial" if price is None else "measured")
    return {1: row, 5: dict(last=reg["scheduled"][4], status="awaiting_data"),
            20: dict(last=reg["scheduled"][19], status="not_due")}


class PriceTest(unittest.TestCase):
    def test_empty_one_side_and_source(self):
        reg, info, *_ = study()
        result = reports(reg)
        row = view.on_day(reg, info, 1, result[1])
        self.assertEqual(row["groups"]["registered_lead"]["pct"], 5.)
        self.assertEqual(row["groups"]["original"]["status"], "no_selection")
        self.assertIsNone(row["pairs"]["primary"]["measured"])
        self.assertEqual(row["pairs"]["primary"]["with_cash"], -5.)
        self.assertEqual(row["pairs"]["primary"]["removed"], ["S01"])
        for n in (5, 20):
            x = view.on_day(reg, info, n, result[n])
            self.assertEqual(x["status"], result[n]["status"])
            self.assertNotIn("companies", x)
            self.assertNotIn("pairs", x)
        info["selected"]["dialogue"] = ["S01"]
        self.assertEqual(view.on_day(reg, info, 1, result[1])["pairs"]["primary"]["measured"], 0.)

    def test_no_price_or_discussion(self):
        reg, info, *_ = study()
        current = reports(reg, None)
        row = view.on_day(reg, info, 1, current[1])
        self.assertEqual(row["status"], "partial")
        self.assertEqual(row["groups"]["questions"]["status"], "missing")
        self.assertFalse(row["pairs"])
        reg, info, *_ = study(False, False)
        row = view.on_day(reg, info, 1, reports(reg)[1])
        self.assertEqual(row["status"], "no_dialogue")
        self.assertFalse(row["pairs"])

    def test_wrong_price_day_group_or_company(self):
        reg, info, *_ = study(False)
        for key, value in (("date", "2024-06-01"), ("first", reg["date"]), ("registration", "old"),
                           ("last", reg["date"]), ("status", "partial"), ("companies", {})):
            with self.assertRaises(ValueError):
                view.on_day(reg, info, 1, dict(reports(reg)[1], **{key: value}))
        actual = reports(reg)[1]
        actual["groups"]["single_追跡"]["members"] = []
        with self.assertRaises(ValueError):
            view.on_day(reg, info, 1, actual)
        actual = reports(reg)[1]
        info["selected"]["original"] = ["S01"]
        with self.assertRaises(ValueError):
            view.on_day(reg, info, 1, actual)

    def test_supplement_entry_and_no_cross_registration(self):
        for revised in (False, True):
            bundle = study(revised)
            reg, info, *_ = bundle
            stamp = datetime.fromisoformat(reg["deadline"])
            if revised:
                info["finished"] = reg["deadline"]
            inputs = SimpleNamespace(supplement=revised)
            with patch.object(guard, "verify", return_value=bundle), \
                    patch.object(view.prices, "evaluate", return_value=(reg, reports(reg))) as prices, \
                    patch.object(guard, "root_dir", return_value=Path("unused")), \
                    patch.object(view.forward, "ledger_path", return_value=Path("unused")):
                data = view.evaluate(None, None, inputs, lambda: stamp)[0]
                self.assertEqual(data["supplemental"], revised)
                self.assertEqual(data["late"], revised)
                self.assertEqual(data["registration"], digest(info))
                cmd = ["--input", "in.json", "--folder", "tmp"]
                if revised:
                    cmd.extend(["--revised", "v4.json", "--supplement"])
                self.assertEqual(view.main(cmd), 0)
                if revised:
                    with self.assertRaises(SystemExit):
                        view.main(cmd[:-1])
                    with self.assertRaises(ValueError):
                        view.evaluate(None, None, SimpleNamespace(supplement=False), lambda: stamp)
                altered = deepcopy(reg)
                altered["date"] = "2020-10-01"
                prices.return_value = altered, reports(reg)
                with self.assertRaises(ValueError):
                    view.evaluate(None, None, inputs, lambda: stamp)
