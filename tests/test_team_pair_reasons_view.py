import unittest

from swing.forward import digest
import team_pair_reasons_view as page
from tests.test_team_deliberation_live_view import fixture


def fixed(first, second):
    return {"forward": (first, second), "reverse": (first, second)}


class LinkTest(unittest.TestCase):
    def test_stable_role_and_different_order(self):
        before = fixed("中立", "判定困難")
        series = dict(solo=before, repeat=before.copy(), defined=before.copy())
        self.assertEqual(page.effect(series, "defined"), page.CONSISTENT)
        series["defined"] = fixed("判定困難", "中立")
        self.assertEqual(page.effect(series, "defined"), page.SWAPPED)
        series["defined"]["reverse"] = ("中立", "中立")
        self.assertEqual(page.effect(series, "defined"), page.gaps.VARIED)
        series["defined"] = fixed("判定困難", "判定困難")
        self.assertEqual(page.effect(series, "defined"), "同じ")
        series["repeat"]["reverse"] = ("判定困難", "中立")
        self.assertIsNone(page.effect(series, "defined"))

    def test_eventual_match_is_not_the_initial_comparison(self):
        values = dict(solo=fixed("中立", "弱める"), repeat=fixed("中立", "弱める"),
                      exchange=fixed("中立", "中立"))
        self.assertIsNone(page.effect(values, "exchange"))
        summary = page.overview({}, {}, {})
        self.assertEqual((summary["total"], summary["main"]), (0, 0))
        self.assertIn("対象なし", page.summary_rows(summary))

    def test_revisit_and_order(self):
        self.assertEqual(page.revisit([("A", "A", "B")]*2), page.first.MEANINGS["reply"])
        self.assertEqual(page.revisit([("A", "B", "A")]*2), page.first.MEANINGS["other"])
        self.assertEqual(page.revisit([("A", "B", "A"), ("A", "A", "A")]), page.gaps.VARIED)

    def test_absent_and_stale_original(self):
        bundle, cases = fixture(topics=False)
        _, reg, _, analysis, snapshot = bundle
        prior = dict(state="not_applicable")
        spec = dict(baseline=digest(analysis), prior=digest(prior), date=reg["date"], source=digest(snapshot),
                    subjects=digest({}), excluded={})
        inputs = None, None, spec, {}, prior, (cases,)
        html = page.render(inputs, prior, bundle, {})
        self.assertIn("対象はありません", html)
        with self.assertRaises(ValueError):
            page.render(inputs, dict(state="complete"), bundle, {})
        snapshot["version"] = "changed"
        with self.assertRaises(ValueError):
            page.render(inputs, prior, bundle, {})
