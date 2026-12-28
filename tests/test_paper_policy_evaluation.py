import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

import paper_policy_holdout as holdout
import paper_policy_evaluation as evaluation
from tests.test_paper_policy_transfer import result


class EvaluationTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.items = [SimpleNamespace(out=Path(folder.name)/str(i)) for i in range(3)]
        self.results = [result(3, 2), result(2, -3), result(5, 7)]
        self.now = holdout.book.moment("2026-05-19", 21)
        self.plans = [dict(days=[day], sealed_at=holdout.book.moment(day, 7).isoformat())
                      for day in ("2026-02-06", "2026-03-06", "2026-04-06")]
        self.seals = []
        for i in (1, 2):
            day = self.plans[i]["days"][0]
            data = holdout.plan(self.plans[i-1:i+1], self.results[i-1], holdout.book.moment(day, 8))
            path = holdout.save_once(self.items[i].out/"holdout-plan", day, data, indent=2)
            self.seals.append(hashlib.sha256(path.read_bytes()).hexdigest())

    def test_order_and_consecutive_parent_results(self):
        def check(seals):
            evaluation.verify_choices(self.items, self.plans, self.results, seals, self.now)

        check(self.seals)
        for seals in ([], self.seals[:1], self.seals[::-1], self.seals[:1]*2):
            with self.assertRaises(ValueError):
                check(seals)
        self.results[1] = result(2, 3)
        with self.assertRaises(ValueError):
            check(self.seals)

    def test_training_period_excluded_and_choices_differ(self):
        periods = [dict(first=str(i), last=str(i), source=str(i)) for i in range(3)]
        report = evaluation.summarize(self.results, periods)
        self.assertEqual(report["net_yen"], -203)
        self.assertEqual([r["policy"] for r in report["tests"]], ["switch", "value"])
        self.assertEqual([r["source"] for r in report["tests"]], ["1", "2"])
        self.assertEqual((report["versus_value"], report["versus_switch"]), (-3, -7))

    def test_removing_only_different_choice_is_inconclusive(self):
        report = evaluation.summarize(self.results, [dict(first="", last="", source="")]*3)
        check = report["robustness"]["value"]
        self.assertEqual(check["rates"]["10"]["without_each"], [None, -3])
        self.assertIsNone(check["minimum_remaining"])
        self.assertTrue(check["reversed_total"])
        self.assertEqual(report["robustness"]["switch"]["rates"]["10"]["without_each"], [-7, None])

    def test_two_adverse_rates_and_single_evaluation(self):
        periods = [dict(first="", last="", source="")]*3
        results = [result(8, 5), result(7, 9), result(-4, -2)]
        item = evaluation.summarize(results, periods)["robustness"]["value"]
        self.assertEqual(item["minimum_remaining"], -4)
        self.assertEqual(item["rates"]["10"]["reversed_without"], [2])
        self.assertEqual(item["rates"]["5"]["without_each"], [-4, 7])
        one = evaluation.summarize(results[:2], periods[:2])["robustness"]["value"]
        self.assertEqual(one["rates"]["5"]["without_each"], [])
        self.assertIsNone(one["minimum_remaining"])
        results[-1] = result(0, 0, "identical_fills")
        held = evaluation.summarize(results, periods)["robustness"]["value"]
        self.assertIsNone(held["reversed_total"])
        self.assertIsNone(held["minimum_remaining"])
