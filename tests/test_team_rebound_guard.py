import unittest

import team_dashboard as page
import team_exchange as ex
from team_examples import fictional
from tests.test_team_exchange import Script


def cases(pairs, revised=True):
    rows = {}
    for i, (contact, change) in enumerate(pairs, 1):
        row = fictional()["S01"]
        research = row["research"]
        research["signals"].update(R1=contact, R2=change)
        research["missing"].pop("rebound")
        rows[f"S{i:02}"] = row
    return ex.public_cases(rows, include_flat=True, defer_rebound=revised)


class GuardTest(unittest.TestCase):
    def test_defer_only_without_a_choice(self):
        pairs = [(r, c) for r in (0, 1, -1) for c in (1, 0, -1)]
        guarded = cases(pairs)
        old = cases(pairs, revised=False)
        script = Script()
        views = ex.specialists(guarded, script)
        earlier = Script()
        ex.specialists(old, earlier)
        untouched = set(guarded) - {"S01", "S02"}
        self.assertEqual(set(script.jobs["rebound"]["schema"]["properties"]), untouched)
        for k in untouched:
            self.assertEqual(old[k], guarded[k])
        for k in ("S01", "S02"):
            self.assertEqual(views[k]["rebound"], {"根拠": "R1", "見方": "判断保留"})
            self.assertIn("機械保留", page.evidence_rows(guarded[k], {"専門": views[k]}))
            self.assertNotIn(k, script.jobs["rebound"]["prompt"])
        for role, job in script.jobs.items():
            if role != "rebound":
                self.assertEqual(job, earlier.jobs[role])
        self.assertNotIn("defer_rebound", str(script.jobs))
        ex.review(guarded, script)
        ex.review(old, earlier)
        for role in ("bull", "bear", "reply", "risk", "lead", "single"):
            self.assertEqual(script.jobs[role], earlier.jobs[role])

    def test_all_deferred_no_call_and_missing_is_not_imputed(self):
        items = cases([(0, 0), (0, 1)])
        script = Script()
        answer = ex.review(items, script)
        self.assertTrue(answer["complete"])
        self.assertNotIn("rebound", script.jobs)
        self.assertIn("接触なし", script.jobs["bull"]["prompt"])
        self.assertFalse(ex.must_defer_rebound({"R1": 0}))
        self.assertFalse(ex.must_defer_rebound({"R2": 1}))
        items["S01"]["signs"]["R2"] = -1
        with self.assertRaises(ValueError):
            ex.specialists(items, Script())

    def test_legacy_rejects_false_evidence_and_new_version_preserves_other_views(self):
        def positive(rows):
            import json
            for v in rows.values():
                v.update(見方="支持材料", 根拠="R2")
            return json.dumps(rows)

        pairs = [(0, 1), (1, 1)]
        old = ex.review(cases(pairs, revised=False), Script(dict(rebound=positive)))
        new = ex.review(cases(pairs), Script(dict(rebound=positive)))
        self.assertFalse(old["complete"])
        self.assertTrue(new["complete"])
        self.assertNotIn("rebound", old["rows"]["S01"]["専門"])
        self.assertEqual(old["rows"]["S02"]["専門"], new["rows"]["S02"]["専門"])
