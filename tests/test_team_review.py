import json
import tempfile
import unittest
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import light_brief
import light_study
import team_review
import team_report
from team_trial import Session
from tests.test_team_debate import fixture


class ReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.budget = team_review.Budget(300000, 2, 2, 3)
        cls.schedule = {label: date(2024, 8, 15) for label in ("S01", "S02")}
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        _, cls.brief = light_brief.demo(cls.root)
        day = cls.brief["packet"]["date"]
        audit, cov, sha = light_study.inputs(cls.root, day)
        market, _ = light_study.market(cls.root, day, audit, cov)
        study = light_study.read_saved(cls.root, day, sha)
        cls.series = {label: market[c] for label, c in study["labels"].items()}

    def trial(self, call, budget=None, dates=None):
        return team_review.review(self.brief, self.series, dates or self.schedule, budget or self.budget, call)

    def test_research_recommendation_never_promotes_or_counts_twice(self):
        def call(job):
            answer = json.loads(fixture(job))
            if job["role"] in team_review.team_debate.VIEWS:
                answer["verdict"] = "非推薦"
            return json.dumps(answer)

        data = self.trial(call)
        self.assertEqual(data["lead"]["status"], "no_eligible")
        for row in data["candidates"].values():
            self.assertEqual(row["status"], "no_recommendation")
            self.assertEqual(row["rebound"]["verdict"], "反発を支持")
            self.assertNotIn("risk", row)

    def test_budget_dates_and_no_eligibility(self):
        for budget, dates, status in [
            (replace(self.budget, capital=100), None, "outside_budget"),
            (replace(self.budget, positions=0), None, "no_slot"),
            (self.budget, dict.fromkeys(self.schedule, None), "unknown_schedule"),
            (self.budget, dict.fromkeys(self.schedule, date(2024, 8, 4)), "near_earnings"),
        ]:
            report = self.trial(fixture, budget, dates)
            self.assertEqual(report["lead"]["status"], "no_eligible")
            for row in report["candidates"].values():
                self.assertEqual(row["screen"]["status"], status)
                self.assertNotIn("risk", row)
        with self.assertRaises(ValueError):
            replace(self.budget, risk_pct=float("nan"))

    def test_lead_cannot_overrule_or_rank_a_missing_opinion(self):
        def call(job):
            if job["role"] == "risk" and job["label"] == "S01":
                return None
            answer = json.loads(fixture(job))
            if job["role"] == "lead":
                self.assertNotIn("S01", job["prompt"])
                self.assertIn("objection", job["prompt"])
                self.assertIn("S02", job["prompt"])
                answer["priority"] = "S01"
            return json.dumps(answer)

        data = self.trial(call)
        self.assertEqual(data["lead"], dict(status="invalid"))
        self.assertEqual(data["candidates"]["S01"]["status"], "incomplete")
        self.assertTrue(data["candidates"]["S02"]["shared_source"])

    def test_risk_cannot_cite_prices_for_missing_earnings(self):
        def call(job):
            if job["role"] == "risk" and job["label"] == "S02":
                self.assertNotIn("業績・財務の裏付け", job["schema"]["properties"]["source"]["enum"])
                return json.dumps(dict(source="業績・財務の裏付け", verdict="要再確認"))
            return fixture(job)

        result = self.trial(call)
        self.assertEqual(result["candidates"]["S02"]["risk"]["status"], "invalid")
        self.assertEqual(result["candidates"]["S02"]["status"], "incomplete")

    def test_no_future_day_or_missing_label(self):
        wrong = dict(self.series)
        wrong["S01"] = wrong["S01"][:-1]
        with self.assertRaises(ValueError):
            team_review.review(self.brief, wrong, self.schedule, self.budget, fixture)
        with self.assertRaises(ValueError):
            self.trial(fixture, dates={"S01": date(2024, 8, 1) + timedelta(days=4)})

    def test_fixed_answers_replay_without_retry_and_settings_are_frozen(self):
        def local(root, out, engine, weights, limit):
            def runner(name, prompt, schema):
                return dict(model=name, text=fixture(dict(schema=schema)), ms=1, tokens=5)
            return Session(out, self.brief, "test", {"temp": 0}, runner, limit)

        with tempfile.TemporaryDirectory() as folder, patch("team_trial.local_session", local):
            args = SimpleNamespace(out=Path(folder), engine=None, weights=None, limit=18,
                                   capital=300000, risk_pct=2, positions=2, earnings_days=3)
            report, new = team_review.run(self.root, args)
            self.assertEqual(new, 18)
            self.assertEqual(report["lead"]["priority"], "全件見送り")
            self.assertEqual(team_review.run(self.root, args), (report, 0))
            self.assertTrue(list((args.out / "review").glob("*.json")))
            with patch("local_analyst.infer", side_effect=AssertionError), patch("urllib.request.urlopen") as network:
                record = team_report.replay(args.out)
                self.assertEqual(record, report)
                text = team_report.render(record)
                for word in ("統括判断　全件見送り", "前年同期の資料不足", "強気の再応答", "同じ資料",
                             "18件", "仮の投資額", "反落の可能性", "逆張り（研究）"):
                    self.assertIn(word, text)
                network.assert_not_called()
            args.capital = 500000
            with self.assertRaises(ValueError):
                team_review.run(self.root, args)
            path = next((args.out / "responses" / "S01-bear-1" / "request").glob("*.json"))
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                team_report.replay(args.out)
            self.assertFalse(path.exists())

    def test_omitted_and_excluded_are_not_reported_as_reviewed(self):
        data = self.trial(fixture, budget=replace(self.budget, positions=0))
        data.update(model="test<script>", calls=[])
        text = team_report.render(data)
        self.assertIn("統括の対象なし", text)
        self.assertIn("保有枠なし", text)
        self.assertNotIn("リスク担当　", text)
        self.assertNotIn("<script>", text)
