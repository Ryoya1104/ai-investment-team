from contextlib import redirect_stdout
from copy import deepcopy
from datetime import date, timedelta
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import light_dates
import light_news
import light_packet
import light_rehearsal
from swing.forward import digest
import team_input_windows as windows
import team_inputs
import team_review


def fixture(root):
    history, _ = light_rehearsal.run(root)
    paths, runs = [], []
    for i, (links, packet) in enumerate(history):
        day, stamp = links["date"], links["reviewed"]
        link = dict(kind="links", date=day, status="checked", reviewed=stamp, sha256=digest(links),
                    packet=dict(sha256=digest(packet), counts=light_packet.counts(packet), targets=2),
                    dates=light_dates.counts(light_dates.attach(root, links)),
                    disclosures=light_news.summary(light_news.build(root, links)))
        run = dict(date=stamp[:10], started=stamp, finished=stamp, events=[
            dict(kind="prices", date=day, status="history_shortfall"),
            dict(kind="roster", date=day, status="checked", study={}), link])
        file = root/"runs"/str(i)/(stamp[:10]+".json")
        file.parent.mkdir(parents=True)
        file.write_text(json.dumps(run), encoding="utf-8")
        data = team_inputs.assemble(root, run, team_review.Budget(300000, 2.0, 2, 3), day, 4, archived=True)
        p = root/"files"/str(i)/(day+".json")
        p.parent.mkdir(parents=True)
        p.write_text(json.dumps(dict(data, checksum=digest(data))), encoding="utf-8")
        paths.append(p)
        runs.append(run)
    return paths, runs


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        f = TemporaryDirectory()
        cls.addClassCleanup(f.cleanup)
        cls.root = Path(f.name)
        cls.paths, cls.runs = fixture(cls.root)
        cls.day = cls.paths[0].stem
        cls.series = windows.inspect(cls.root, cls.paths)

    def test_correction(self):
        before, after = self.series["snapshots"]
        first, second = [v["companies"]["S01"] for v in (before, after)]
        self.assertEqual([f["case"]["signs"]["F2"] for f in (first, second)], [1, -1])
        effect = self.series["differences"][0]
        self.assertTrue(effect["S01"]["case"])
        self.assertIn("F2", effect["S01"]["signs"])
        self.assertEqual(effect["S01"]["revised"], ["10"])
        self.assertEqual(effect["S01"]["new"], [])
        self.assertEqual(effect["S01"]["finance"], "内容に差")
        self.assertEqual(effect["S02"]["finance"], "保留継続")
        self.assertEqual(len(windows.inspect(self.root, self.paths[:1])["snapshots"]), 1)
        budget = team_review.Budget(**before["budget"])
        with self.assertRaises(ValueError):
            team_inputs.assemble(self.root, self.runs[0], budget, self.day, 4)

    def test_time_and_disclosure_identity(self):
        a = self.series["snapshots"][1]
        firm = a["companies"]["S01"]
        data = deepcopy(firm["releases"])
        self.assertTrue(data["events"])
        at = windows.instant(a["cutoff"])
        event = data["events"][0]
        event["received"] = at.isoformat()
        same = windows.verify_release(self.day, at, data)
        self.assertEqual(firm["disclosed"], same)
        event["received"] = (at+timedelta(seconds=1)).isoformat()
        with self.assertRaises(ValueError):
            windows.verify_release(self.day, at, data)
        event["received"] = at.isoformat()
        data["events"].append(event)
        with self.assertRaises(ValueError):
            windows.verify_release(self.day, at, data)
        seen = deepcopy(same)
        seen[event["number"]]["source_sha256"] = "changed"
        delta = windows.changes(firm, dict(firm, disclosed=seen))
        self.assertEqual(delta["revised"], [event["number"]])
        self.assertEqual(delta["new"], [])
        held = windows.changes(dict(firm, releases={"status": "held"}, disclosed={}), firm)
        self.assertEqual(held["releases"], "保留を含む")
        self.assertFalse(held["case"])

    def test_calendar_day_changes_gate(self):
        stamp = date.fromisoformat(self.day)
        scheduled = stamp+timedelta(days=4)
        budget = team_review.Budget(300000, 2.0, 2, 3)
        with patch.object(team_review, "exit_values", return_value=None):
            x = team_review.screen([], stamp, scheduled, budget)
            y = team_review.screen([], stamp+timedelta(days=1), scheduled, budget)
        self.assertEqual([x["status"], y["status"]], ["no_exit", "near_earnings"])
        firm = self.series["snapshots"][1]["companies"]["S01"]
        before, after = [dict(firm, screen=v, case=dict(firm["case"], gate=v["status"])) for v in (x, y)]
        delta = windows.changes(before, after)
        self.assertFalse(delta["schedule"])
        self.assertTrue(delta["case"] and delta["screen"])

    def test_mixed_records(self):
        a, b = self.series["snapshots"]
        for key in ("budget", "date", "study", "source", "stopped"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                windows.compare(a, dict(b, **{key: a[key] if key == "source" else "other"}))
        with self.assertRaises(ValueError):
            windows.compare(b, a)
        with self.assertRaises(ValueError):
            windows.compare(a, a)
        for what in ("code", "sign"):
            changed = deepcopy(b)
            row = changed["companies"]["S01"]
            if what == "code":
                row["code"] = "00000"
            else:
                row["case"]["signs"]["T1"] = 4
            with self.assertRaises(ValueError):
                windows.compare(a, changed)
        for item in ("version", "name", "model_calls"):
            changed = team_inputs.load(self.paths[0])
            if item == "version":
                changed["version"] = 2
            elif item == "name":
                changed["report"]["rows"]["S01"]["name"] = "different"
            else:
                changed["report"][item] = 1
            with patch.object(team_inputs, "load", return_value=changed), self.assertRaises(ValueError):
                windows.inspect(self.root, self.paths[:1])

    def test_latest_and_cli_without_writes(self):
        def snapshot():
            return {p: p.read_bytes() for p in self.root.rglob("*.json")}
        before = snapshot()
        with (patch.object(windows, "root_dir", return_value=self.root),
              patch("urllib.request.urlopen") as web, patch("local_analyst.infer") as infer,
              patch("light_review.history", return_value=(self.runs[1], [{"day": self.day}])) as last):
            same = windows.inspect(self.root, self.paths, latest=True)
            self.assertEqual(same, self.series)
            fresh = windows.inspect(self.root, self.paths[:1], latest=True)
            self.assertTrue(fresh["snapshots"][-1]["latest"])
            self.assertEqual(fresh["differences"], self.series["differences"])
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(windows.main(["--inputs", *map(str, self.paths), "--latest"]), 0)
            self.assertIn("保留継続", out.getvalue())
            last.return_value = self.runs[1], [{"day": "another"}]
            with self.assertRaises(ValueError):
                windows.inspect(self.root, self.paths, latest=True)
            web.assert_not_called()
            infer.assert_not_called()
        self.assertEqual(snapshot(), before)
