from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import light_team_check
from swing.forward import digest
import team_calendar_review as audit
import team_daily_review as daily
from tests import test_light_team_check as data
from tests.test_team_daily_review import study
from tests.test_light_dates import plan


class CalendarTests(unittest.TestCase):
    def test_changed_unset_and_missing(self):
        date = "2026-03-16"
        source = dict(status="observed", upcoming=[dict(plan(), previous="2026-04-22")], undecided=[])
        row = dict(schedule="2026-04-28")
        known = audit.explain(source, row, date)
        self.assertEqual(known["status"], "known")
        for term in ("2026-04-28", "2026-03-10", "2026-04-22", "通期"):
            self.assertIn(term, audit.render(dict(known, day=date)))
        with self.assertRaises(ValueError):
            audit.explain(source, row, "2026-03-09")
        source["undecided"] = [plan(SchDate="", FQName="2Q")]
        with self.assertRaises(ValueError):
            audit.explain(source, row, date)
        item = audit.explain(source, dict(schedule="発表日未定"), date)
        self.assertEqual(item["status"], "undecided")
        self.assertIn("第2四半期", item["text"])
        self.assertNotIn("04-28", item["text"])
        missing = dict(schedule="予定未確認")
        seen = {audit.explain(dict(status=k), missing, date)["text"]
                for k in ("pending", "empty", "no_record", "error", "invalid")}
        absent = audit.explain(dict(status="observed", upcoming=[], undecided=[]), missing, date)
        self.assertEqual(len(seen | {absent["text"]}), 6)

    def test_actual_run_selection_and_inconsistent_schedule(self):
        class fixture(data.CheckTest):
            pass
        fixture.setUpClass()
        self.addCleanup(fixture.doClassCleanups)
        root, day = fixture.root, fixture.day
        event = dict(fixture.run_data, date=day)
        report = light_team_check.inspect(root, event, day)
        saved = dict(date=day, report=report, run_sha256=digest(event))
        for stamp, log in [("older", event), ("today", dict(event, status="unrelated"))]:
            path = root/"runs"/stamp/(day+".json")
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(log), encoding="utf-8")
        with patch("urllib.request.urlopen") as web:
            lookup = audit.inspect(root, saved)
            self.assertEqual(set(lookup), {"S01", "S02"})
            with patch.object(audit.team_inputs, "load", return_value=saved), patch.object(audit, "root_dir", return_value=root):
                self.assertEqual(audit.main(["--input", "sample"]), 0)
            web.assert_not_called()
        with self.assertRaises(ValueError):
            audit.inspect(root, dict(saved, run_sha256="different"))
        changed = deepcopy(saved)
        changed["report"]["rows"]["S01"]["schedule"] = "2028-03-31"
        with self.assertRaises(ValueError):
            audit.inspect(root, changed)
        with patch.object(audit.light_dates, "attach", return_value={}):
            with self.assertRaises(ValueError):
                audit.inspect(root, saved)

    def test_daily_names_and_cutoff(self):
        args = list(study())
        args[1] = deepcopy(args[1])
        reg = args[0][1]
        row = args[1]["report"]["rows"]["S01"]
        row["schedule"] = "予定未確認"
        reg["initial"]["source"] = digest(args[1])
        args[-1][1] = digest(reg), args[-1][1][1]
        item = dict(audit.explain(dict(status="empty"), row, reg["date"]), name=row["name"],
                    code=reg["initial"]["rows"]["S01"]["code"], at=reg["initial"]["cutoff"], day=reg["date"])
        self.assertIn("履歴の回答は空", daily.render(*args, schedules={"S01": item}))
        for key in ("day", "at", "code", "name", "schedule"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                daily.render(*args, schedules={"S01": dict(item, **{key: "different"})})

    def test_schedules_cover_all_candidates_before_selection(self):
        choices = [dict(code=k, selected=k != "56780") for k in ("12340", "56780", "90120")]
        study = dict(labels={"S01": "90120", "S02": "12340"}, candidates=choices)
        links = dict(entries=[dict(code=k["code"]) for k in choices])
        plans = {k["code"]: dict(status="empty", sha256=k["code"]) for k in choices}
        expected = audit.light_dates.counts(plans)
        filtered = audit.selected_plans(study, links, plans, expected)
        self.assertEqual(filtered, {"90120": plans["90120"], "12340": plans["12340"]})
        self.assertEqual(len(plans), 3)
        wrong = deepcopy(plans)
        wrong["56780"]["sha256"] = "changed"
        with self.assertRaises(ValueError):
            audit.selected_plans(study, links, wrong, expected)
        with self.assertRaises(ValueError):
            audit.selected_plans(study, links, filtered, audit.light_dates.counts(filtered))
        for change in (lambda x: x[0]["labels"].update(S01="56780"),
                       lambda x: x[0]["labels"].update(S01="12340"),
                       lambda x: x[0]["candidates"].append(choices[1]),
                       lambda x: x[1]["entries"].pop(1),
                       lambda x: x[1]["entries"].append(links["entries"][0])):
            inputs = deepcopy([study, links, plans, expected])
            change(inputs)
            with self.assertRaises(ValueError):
                audit.selected_plans(*inputs)
