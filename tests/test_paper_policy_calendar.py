from copy import deepcopy
from dataclasses import replace
from unittest import TestCase

import paper_policy_calendar as study
import paper_policy_replay as replay
from swing.synthetic import business_dates


class ScheduleTest(TestCase):
    def setUp(self):
        self.samples = list(replay.demo())
        self.days = business_dates(self.samples[0][0], 12)
        for sample in self.samples:
            sample[3]["S01"]["schedule"] = self.days[-1]

    def analyze(self):
        report = replay.compare(self.samples)
        saved = deepcopy(report)
        result = study.analyze(report, self.samples, self.days)
        self.assertEqual(report, saved)
        return result

    def test_fifth_session_inclusive_and_gap_avoided(self):
        self.samples[0][3]["S01"]["schedule"] = self.days[5]
        data = self.analyze()
        self.assertEqual(data["excluded"], {self.days[0]: ["S01"]})
        row = data["accounts"]["value"]["lead"]
        self.assertEqual(row["delta"], 1209.4)
        self.assertEqual(row["new_net"], 0)
        self.assertEqual(row["status"], "no_fills")
        self.assertEqual(row["removed_orders"], [self.days[0]])
        self.assertEqual(row["later_changes"], [self.days[1]])
        self.assertEqual(row["unfilled"], 2)
        self.assertEqual(sum(row["weeks"].values()), row["delta"])

    def test_after_window_and_unchanged_comparison(self):
        self.samples[0][3]["S01"]["schedule"] = self.days[6]
        result = self.analyze()
        self.assertEqual(result["excluded"], {})
        self.assertEqual(result["accounts"]["switch"]["lead"]["delta"], 0)
        self.assertEqual(result["accounts"]["switch"]["lead"]["status"], "identical_fills")

    def test_never_use_hindsight_for_pending_or_expired(self):
        self.samples[-1][3]["S01"]["schedule"] = self.days[8]
        self.samples[0] = (*self.samples[0][:4], None, True)
        self.samples[0][3]["S01"].pop("schedule")
        data = self.analyze()
        self.assertTrue(data["incomplete_coverage"])
        self.assertEqual(data["excluded"], {self.days[3]: ["S01"]})
        self.assertFalse(data["accounts"]["value"]["lead"]["pending"])

    def test_next_reviewed_company_can_take_the_same_slot(self):
        self.samples = self.samples[:2]
        _, _, _, firms, answers, _ = self.samples[0]
        firms["S02"] = dict(firms["S01"], code="44440")
        answers["S02"] = deepcopy(answers["S01"])
        for _, _, market, *_ in self.samples:
            market["44440"] = [replace(b, code="44440") for b in market["33330"]]
        firms["S01"]["schedule"] = self.days[5]
        result = self.analyze()["accounts"]["value"]["lead"]
        self.assertEqual(result["replacements"], [self.days[0]])
        self.assertEqual(result["fill_changes"], [self.days[1]])
        self.assertEqual(result["delta"], 0)

    def test_no_short_calendar_or_invalid_schedule(self):
        report = replay.compare(self.samples)
        for bad in (self.days[:8], self.days[1:], self.days[:1]+self.days):
            with self.assertRaises(ValueError):
                study.analyze(report, self.samples, bad)
        for wrong in ("未定", self.days[0], self.days[1]):
            self.samples[0][3]["S01"]["schedule"] = wrong
            with self.assertRaises(ValueError):
                self.analyze()
