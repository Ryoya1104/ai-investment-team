from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_deliberation as trial
import team_deliberation_forward as guard
from tests.test_team_deliberation import sample, answer


def example(revised=False, topics=True):
    source, first, data = sample()
    day = source["date"]
    source.update(report=dict(cutoff=day+"T15:50:00+09:00"), version=4)
    start = day+"T16:00:00+09:00"
    edges = [day+"T16:%02d:00+09:00" % i for i in range(1, 35)]
    first["logs"] = [dict(started=start, finished=edges[0], status="completed")]
    if not topics:
        data.update(topics={}, rounds={})
    reg = dict(date=day, cutoff=source["report"]["cutoff"], checksum="original",
               initial=dict(date=day, source=digest(source), trial=digest(first), model=trial.MODELS[0],
                            rows={"S01": dict(gate="held")}, finished=edges[0],
                            plan=digest(dict(settings={})), cutoff=source["report"]["cutoff"]),
               frozen_at=edges[1], deadline=edges[-1])
    if revised:
        reg["initial"].update(source="old", trial="older", finished=start)
        data["rounds"] = None
    spec, _ = trial.sample(day, source, first, data, "live")
    result = dict(trial.study(data, answer), protocol=digest(spec), date=day)
    names = (list(guard.DISCUSSION) if topics else [])+list(result["turns"])[1:]
    logs = [dict(name=k, actor="peer" if k in guard.PEER else "original", status="completed",
                 started=edges[i+2], finished=edges[i+3]) for i, k in enumerate(names)]
    discussion = None
    if not revised:
        discussion = dict(rounds=result["rounds"], state="complete" if topics else "not_applicable",
                          logs=logs[:5] if topics else [])
        logs = logs[5:] if topics else logs
    result.update(logs=logs)
    return (reg, spec, first, discussion, result, revised), source, data


class ForwardTest(unittest.TestCase):
    def test_version_and_conversation(self):
        inputs = example()[0]
        saved = guard.prepare(*inputs)
        self.assertTrue(saved["compared"])
        self.assertEqual(saved["selected"]["questions"], ["S01"])
        self.assertFalse(saved["selected"]["dialogue"])
        self.assertFalse(saved["policy"]["changes_priority"])
        self.assertFalse(saved["policy"]["orders"])
        self.assertEqual(saved["policy"]["primary"], 5)
        outside = guard.prepare(*example(topics=False)[0])
        self.assertFalse(outside["compared"])
        self.assertEqual(set(outside["selected"]), {"original", "repeat", "timing"})

    def test_guards(self):
        for change in ("early", "missing", "actor", "mapping", "date", "priority", "replay"):
            with self.subTest(change=change):
                args = example()[0]
                reg, _, first, discussion, item, _ = args
                if change == "early":
                    item["logs"][0]["started"] = reg["initial"]["finished"]
                if change == "missing":
                    discussion["logs"].pop()
                if change == "actor":
                    discussion["logs"][1]["actor"] = "original"
                if change == "mapping":
                    reg["initial"]["rows"]["S02"] = {}
                if change == "date":
                    item["date"] = "2023-01-01"
                if change == "priority":
                    item["turns"]["questions"]["priority"] = "S01"
                if change == "replay":
                    first["state"] = "held"
                with self.assertRaises(ValueError):
                    guard.prepare(*args)

    def test_deadline_and_original_protected(self):
        inputs, *_ = example()
        reg = inputs[0]
        record = guard.prepare(*inputs)
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp)/"registered"
            for clock in (None, lambda: datetime.fromisoformat(reg["deadline"]),
                          lambda: datetime.fromisoformat(reg["frozen_at"])):
                with self.assertRaises(ValueError):
                    guard.register(ledger, reg, record, clock)
            clock = lambda: datetime.fromisoformat(record["finished"])
            first, created = guard.register(ledger, reg, record, clock)
            self.assertTrue(created)
            self.assertEqual(guard.register(ledger, reg, record), (first, False))
            self.assertFalse(ledger.exists())
            edited = deepcopy(record)
            edited["selected"]["dialogue"].append("S01")
            with self.assertRaises(ValueError):
                guard.register(ledger, reg, edited, clock)
            self.assertEqual(guard.register(ledger, reg, record), (first, False))

    def test_supplement_cannot_overwrite(self):
        data = example(revised=True)[0]
        reg = data[0]
        record = guard.prepare(*data)
        with TemporaryDirectory() as tmp:
            target = Path(tmp)/"registered"
            with self.assertRaises(ValueError):
                guard.register(target, reg, record, lambda: datetime.fromisoformat(record["finished"]))
            self.assertFalse(list(Path(tmp).iterdir()))
            with self.assertRaises(SystemExit):
                guard.main(["--register", "--folder", tmp, "--input", "in.json", "--revised", "v4.json"])

    def test_entry_and_replay(self):
        values, source, packet = example()
        reg, _, first, discussion, result, _ = values
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root/"registered"
            args = SimpleNamespace(input=root/"a.json", folder=root, revised=None, supplement=False)
            live = (source, dict(settings={}), first, discussion, packet)
            with patch.object(guard, "root_dir", return_value=root), \
                    patch.object(guard.forward, "initial", return_value=reg["initial"]), \
                    patch.object(guard.forward, "ledger_path", return_value=ledger), \
                    patch.object(guard.forward, "load", return_value=reg), \
                    patch.object(guard, "private_folder", return_value=root), \
                    patch.object(trial, "live_records", return_value=live), \
                    patch.object(trial, "conduct", return_value=({reg["date"]: result}, 0)):
                rec = guard.verify(root, ledger, args, lambda: datetime.fromisoformat(result["logs"][-1]["finished"]))
                self.assertTrue(rec[2])
                cmd = ["--input", "a.json", "--folder", tmp]
                self.assertEqual(guard.main([*cmd, "--check"]), 0)
                self.assertEqual(guard.main([*cmd, "--supplement"]), 0)
                source["report"]["cutoff"] = "other"
                with self.assertRaises(ValueError):
                    guard.main([*cmd, "--check"])
