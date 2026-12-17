from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_support_view as page
from tests.test_team_support_trial import fixture, simulated


def example(blank=False):
    day = "2026-12-16"
    source = fixture()
    data = page.study.subject(*source) if not blank else {}
    row = source[2]
    row["companies"]["S01"].update(high=dict(close=101, high=100, mean=91.23), code="12340", name="検査<会社>")
    row["items"][0].update(uses=1, right="T1")
    if blank:
        row["items"] = []
    prior = dict(mode="supplement", date=day, daily={day: row}, counts=page.study.audit.analyze({day: row}),
                 saved=digest({"test": True}), discussion=digest({day: {}}))
    prior["checksum"] = digest(prior)
    plan = dict(date=day, origin=digest(prior))
    bundle = None, {}, {day: (plan, data)}, prior
    if blank:
        record = dict(state="not_applicable")
    else:
        logs = [dict(started=day+"T10:00:00+09:00", finished=day+"T10:01:00+09:00")]*7
        record = dict(page.study.study(data, simulated), logs=logs, date=day, protocol=digest(plan))
    return bundle, {day: record}


class ScreenTests(unittest.TestCase):
    def test_nested_evidence(self):
        bundle, results = example()
        with patch.object(page.study, "conduct", return_value=(results, 0)):
            html = page.render(bundle)
        for term in ("実測の補足", "検査&lt;会社&gt;", "1234", "91.23円", "説明を追加", "除外・逆順",
                     "同文では同じ、修正の2回とも変化", "弱気の再判定の比較は対象外", "根拠が重複"):
            self.assertIn(term, html)
        self.assertNotIn("<会社>", html)
        self.assertNotIn("<script", html)
        self.assertEqual(html.count("<article"), 1)
        self.assertEqual(html.count("<h3>弱気の指摘"), 2)
        self.assertIn('href="#2026-12-16-S01"', html)

    def test_absent_and_limits(self):
        bundle, results = example(True)
        with patch.object(page.study, "conduct", return_value=(results, 0)):
            html = page.render(bundle)
            self.assertIn("対象なし", html)
            self.assertNotIn("<article", html)
            bundle[-1]["date"] = "other"
            with self.assertRaises(ValueError):
                page.render(bundle)
        with self.assertRaises(ValueError):
            page.price_check(dict(close=92, high=100, mean=90))

    def test_not_another_supplement(self):
        bundle, output = example()
        reg = dict(date="2026-12-16", initial=dict(rows={"S01": dict(code="12340")}))
        daily = dict(supplemental=True), reg, {"test": True}, {}, None
        with patch.object(page.study, "prepare", return_value=bundle), \
                patch.object(page.study, "conduct", return_value=(output, 0)):
            values, time = page.daily(None, daily)
            self.assertIn("二重に数えたか", values["S01"])
            self.assertIn("10:01:00", time)
            reg["initial"]["rows"]["S01"]["code"] = "56780"
            with self.assertRaises(ValueError):
                page.daily(None, daily)
            daily[0]["supplemental"] = False
            with self.assertRaises(ValueError):
                page.daily(None, daily)


def protocol(root):
    bundle, _ = example()
    _, settings, samples, prior = bundle
    for plan, data in samples.values():
        plan.update(subjects=digest(data), instructions=digest(page.study.GUIDE),
                    models=list(page.study.audit.debate.MODELS), initial="complete")
    return root, settings, samples, prior


def actor(model, job):
    role = "original" if model == page.study.audit.debate.MODELS[0] else "peer"
    return dict(reported_model=None, text=simulated(role, job), ms=1, input_tokens=1,
                cached_input_tokens=0, output_tokens=1)


class PartialTests(unittest.TestCase):
    def test_read_verified_first_role_only(self):
        def timed_out(model, job):
            if job["name"] == "revised":
                raise TimeoutError
            return actor(model, job)
        with TemporaryDirectory() as temp:
            bundle = protocol(Path(temp))
            study = page.study
            result, n = study.conduct(bundle, 7, timed_out)
            day, = result
            self.assertEqual((result[day]["state"], n), ("held", 6))
            files = {p: p.read_bytes() for p in Path(temp).rglob("*") if p.is_file()}
            replayed, n = study.replay(bundle)
            part = replayed[day]
            self.assertEqual((part["state"], n), ("partial", 0))
            self.assertFalse(part["reviews"])
            self.assertNotIn("logs", part)
            self.assertTrue(all(not row["peer"] for row in part["rows"].values()))
            summary = study.summarize(bundle[2], replayed)
            self.assertEqual((summary["eligible"], summary["peer_held"]), (2, 1))
            self.assertNotIn("peer_same", summary)
            page_html = page.render(bundle)
            self.assertIn("応答未確認で再判定を保留", page_html)
            self.assertIn("強気役の回答のみ照合", page_html)
            self.assertEqual(files, {p: p.read_bytes() for p in Path(temp).rglob("*") if p.is_file()})
            part["rows"]["S01_T2"]["peer"] = {"initial": {}}
            with self.assertRaises(ValueError):
                study.summarize(bundle[2], replayed)
            # 保留中でも、保存してある問いの改変は検出する
            req, = Path(temp).glob("**/guided/request/*.json")
            req.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                study.replay(bundle)

    def test_unstarted_and_missing_strong_are_not_counted(self):
        for failed in (True, False):
            def maybe_failed(model, job):
                if failed:
                    raise TimeoutError
                return actor(model, job)
            with self.subTest(failed=failed), TemporaryDirectory() as temp:
                bundle = protocol(Path(temp))
                study = page.study
                study.conduct(bundle, 5, maybe_failed)
                replayed, _ = study.replay(bundle)
                self.assertEqual(next(iter(replayed.values()))["state"], "held")
                with self.assertRaises(ValueError):
                    page.render(bundle)

    def test_later_day_is_independent(self):
        with TemporaryDirectory() as temp:
            root, settings, samples, prior = protocol(Path(temp))
            first, = samples
            next_day = "2026-12-17"
            old, data = samples[first]
            after = {next_day: (dict(old, date=next_day), data)}
            study = page.study

            def fail(model, job):
                if job["name"] == "after":
                    raise TimeoutError
                return actor(model, job)
            study.conduct((root, settings, samples, prior), 7, fail)
            study.conduct((root, settings, after, prior), 7, actor)
            joined = {**samples, **after}
            replayed, fresh = study.replay((root, settings, joined, prior))
            self.assertEqual([v["state"] for v in replayed.values()], ["partial", "complete"])
            counts = study.summarize(joined, replayed)
            self.assertEqual((fresh, counts["peer_held"], counts["peer_changed"]), (0, 1, 1))
