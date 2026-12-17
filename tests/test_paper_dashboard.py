import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import paper_daily as daily
import paper_dashboard as dashboard
import paper_quota as quota
from paper_book import balance, commit, moment, RULES
from swing.forward import digest


DAY = "2026-01-05"
NEXT = "2026-01-06"
AT = moment(DAY, 21)
WINDOW = dict(usedPercent=90, windowDurationMins=10080, resetsAt=int(AT.timestamp()))
RAW = dict(limitId="codex", primary=WINDOW, credits=dict(balance="0"), private="omit-me")


class DashboardTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.account = balance(RULES["capital"])

    def extract(self):
        html = (self.home/"dashboard.html").read_text(encoding="utf-8")
        payload = html.split('id="records">')[1].split("</script>")[0]
        return json.loads(payload)

    def test_quota_windows_credit_and_unknowns(self):
        data = dict(RAW, secondary=dict(WINDOW, windowDurationMins=300))
        clean = quota.snapshot(data, AT)
        self.assertEqual(clean["balance"], "0")
        self.assertEqual([w["minutes"] for w in clean["windows"]], [10080, 300])
        self.assertEqual(clean["windows"][0]["reset"], AT.isoformat())
        for invalid in [dict(RAW, limitId="other"), {}, dict(credits={"balance": "NaN"}),
                        dict(primary=dict(WINDOW, usedPercent=101))]:
            with self.assertRaises(ValueError):
                quota.snapshot(invalid, AT)

    def test_fallback_does_not_expose_private_fields(self):
        def offline():
            raise TimeoutError()
        self.assertIsNone(dashboard.quota(self.home, AT, offline))
        first = dashboard.quota(self.home, AT, lambda: RAW)
        later = dashboard.quota(self.home, moment(NEXT, 7), offline)
        self.assertEqual(dict(first, cached=True), later)
        self.assertNotIn("omit-me", (self.home/"usage.json").read_text())

    def test_inline_data_is_inert(self):
        unsafe = "</script><img src=x onerror=alert(1)>"
        doc = dashboard.render(dict(message=unsafe))
        self.assertNotIn(unsafe, doc)
        self.assertIn("default-src 'none'", doc)
        self.assertIn("script-src 'sha256-", doc)
        self.assertEqual(doc.count("</script>"), 2)

    def test_missing_session_is_not_recreated(self):
        row = commit(self.home, None, DAY, NEXT, self.account, AT, "保留", trial="missing")
        info = dashboard.brief(self.home, row)
        self.assertTrue(info["mismatch"])
        self.assertIsNone(info["review"])
        self.assertFalse((self.home/"sessions").exists())

    def test_exact_trial_only_and_no_new_call(self):
        firms = {"S01": dict(name="試験", observations={"T2": "確認"}, assessment="慎重")}
        result = dict(state="complete", logs=[], comparison=dict(
            rows={"S01": {"統括": {"評価": "慎重"}}}, single="S01", lead="留保"))
        row = commit(self.home, None, DAY, NEXT, self.account, AT, "保留",
                     trial=digest(result), source="saved", firms=firms)
        meta = dict(source_sha256="saved", cutoff=AT.isoformat())
        cases = dict(S01={})
        plan = dict(meta, model=RULES["model"])
        with patch.object(dashboard.team_session, "source", return_value=(meta, cases)), \
             patch.object(dashboard.team_session, "plan_for", return_value=plan), \
             patch.object(dashboard.team_session, "evaluate", return_value=(result, 0)) as check, \
             patch.object(dashboard, "pack", return_value={"比較": {"T2": "確認"}, "不足": {}}):
            self.assertEqual(dashboard.brief(self.home, row)["review"]["single"], "S01")
            self.assertEqual(check.call_args.kwargs, {"limit": 0})
            self.assertTrue(dashboard.brief(self.home, dict(row, trial="changed"))["mismatch"])

    def test_refresh_preserves_pending_without_running_decision(self):
        day = commit(self.home, None, DAY, NEXT, self.account, AT, "候補なし")
        original = (self.home/"journal"/(DAY+".json")).read_bytes()
        with patch.object(daily, "installed_cli", side_effect=OSError), \
             patch.object(daily, "root_dir", return_value=self.home/"light"), \
             patch.object(daily.team_inputs, "private_folder", return_value=self.home), \
             patch.object(daily, "process") as process:
            daily.publish(self.home, [day], "仮計算", (NEXT, self.account), moment(NEXT, 17))
            self.assertIn("dashboard.html", (self.home/"latest.html").read_text(encoding="utf8"))
            self.assertEqual(daily.main(["--start", DAY, "--dashboard"]), 0)
            process.assert_not_called()
            data = self.extract()
            self.assertIsNone(data["usage"])
            self.assertEqual(data["pending"], [NEXT, self.account])
            self.assertIsNone(data["days"][0]["review"])
            self.assertEqual(original, (self.home/"journal"/(DAY+".json")).read_bytes())
            commit(self.home, day, NEXT, "2026-01-07", self.account, moment(NEXT, 21), "候補なし")
            daily.main(["--start", DAY, "--dashboard"])
            self.assertIsNone(self.extract()["pending"])
