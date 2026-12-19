from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import paper_policy_attribution as audit
from tests.test_paper_policy_forward import prepare, populate, book, forward


def paired(samples):
    rows = []
    for day, _, _, firms, answers, _ in samples:
        rows.append(dict(date=day, firms={k:dict(f, assessment=answers and answers[k]["統括"]["評価"]) for k,f in firms.items()}))
    return audit.replay.compare(samples), rows


class AttributionTest(TestCase):
    def test_filter_and_later_shared_candidate_move_in_opposite_directions(self):
        samples = list(audit.replay.demo())
        # 初日は下落で切替側が見送り、翌日上昇で切替側だけに枠がある。
        for i, price in enumerate((98, 102)):
            bars = samples[i][2][audit.replay.BENCH]
            bars[-1] = replace(bars[-1], c=price, ac=price, h=price+1, l=price-1, o=price)
        # 2日目の注文は翌朝に買え、同日中に決済。
        samples[1][3]["S01"]["screen"].update(limit=98, stop=86, width=10)
        report, rows = paired(samples)
        result = audit.describe(report, rows)
        first, second = result["events"][:2]
        self.assertEqual(first["switch"]["status"], "filtered")
        self.assertEqual(second["value"]["status"], "holding")
        self.assertEqual(second["eligible"], "both")
        self.assertGreater(first["delta_yen"], 0)
        self.assertLess(second["delta_yen"], 0)
        self.assertAlmostEqual(result["total"]["delta_yen"], first["delta_yen"] + second["delta_yen"])
        self.assertEqual(result["total"]["pending"], 1)
        self.assertEqual(result["total"]["closed_losses"]["switch"]["count"], 1)
        self.assertAlmostEqual(result["total"]["closed_losses"]["value"]["net_yen"], -1209.4)

    def test_unfilled_and_pending_and_unreviewed(self):
        samples = list(audit.replay.demo())
        result = audit.describe(*paired(samples))
        self.assertEqual(result["events"][2]["value"]["status"], "unfilled")
        self.assertIsNone(result["events"][-1]["delta_yen"])
        samples[0] = (*samples[0][:4], None, False)
        samples[1] = (*samples[1][:-1], True)
        report, rows = paired(samples)
        result = audit.describe(report, rows)
        self.assertEqual(result["events"][0]["value"]["status"], "unreviewed")
        self.assertEqual(result["events"][1]["value"]["status"], "expired")

    def test_funding_before_higher_rank_and_rejection(self):
        samples = list(audit.replay.demo())[:1]
        _, _, market, firms, answers, _ = samples[0]
        first = firms.pop("S01")
        for label, code in (("S01", "11110"), ("S02", "33330"), ("S03", "22220"), ("S04", "44440")):
            market[code] = [replace(market["33330"][0], code=code)]
            firms[label] = dict(first, code=code, screen=dict(first["screen"]))
            answers[label] = dict(answers["S01"])
        firms["S01"]["screen"].update(limit=4000, stop=3990)
        answers["S04"]["統括"] = {"評価": "保留"}
        rows = audit.describe(*paired(samples))["events"]
        self.assertEqual([r["switch"]["status"] for r in rows],
                         ["funding", "pending", "lower_rank", "not_selected"])

    def test_open_mark_and_changed_admission(self):
        report, rows = paired(list(audit.replay.demo())[:2])
        result = audit.describe(report, rows)
        self.assertEqual(result["events"][0]["value"]["status"], "open")
        self.assertAlmostEqual(result["events"][0]["value"]["net"], 295)
        rows[0]["firms"]["S01"]["assessment"] = "保留"
        with self.assertRaises(ValueError):
            audit.describe(report, rows)

    def test_score_required_and_read_only(self):
        with TemporaryDirectory() as tmp:
            args, days, api, prior = prepare(Path(tmp))
            args.sha = forward.run(args, book.moment(days[0],22))["sha"]
            end = book.moment(days[-2],22)
            with patch("paper_policy_forward.evaluate", side_effect=AssertionError), self.assertRaises(ValueError):
                audit.review(args, end)
            populate(args, days, api, prior)
            args.action = "score"
            forward.run(args, end)
            path, = (args.out/"score").glob("*.json")
            before = path.stat().st_mtime_ns
            result = audit.review(args, end)
            self.assertEqual(result["events"], [])
            self.assertGreater(len(result["weeks"]), 1)
            self.assertEqual(path.stat().st_mtime_ns, before)
            doc = json.loads(path.read_text(encoding="utf8"))
            doc["primary"]["delta"] += 1
            path.write_text(json.dumps(doc),encoding="utf8")
            with self.assertRaisesRegex(ValueError, "再現"):
                audit.review(args, end)
