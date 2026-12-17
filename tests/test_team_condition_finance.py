from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from swing.forward import digest
import team_change_view as view
import team_condition_finance as finance
import team_question_changes as changes
from tests import test_team_debate_run as runner
from tests.test_team_financial_detail import check, filing, prior, annual, revision


class ReadingTests(unittest.TestCase):
    def test_expected_uses_amounts_independent_of_wording(self):
        self.assertEqual(finance.operating({}), finance.NO_PAIR)
        for earlier, later, term in ((-1, 3, "赤字から黒字"), (1, -1, "黒字から赤字"),
                                     (0, 1, "一方か両方がゼロ"), (-2, -1, "両期赤字"), (4, 3, "両期黒字")):
            pair = dict(prior=earlier, current=later, fact="文言を照合に使わない")
            self.assertEqual(finance.operating(pair), term)
        record = check([annual(NxFOP="-45", NxFNp="-79"), revision(FOP="-45", FNP="-26")])
        self.assertEqual(list(finance.expected(record).values()), ["補足に比較なし", "据え置き", "引き上げ", "補足に警告なし"])
        self.assertEqual(finance.direction(dict(prior=0, current=-1)), "引き下げ")
        self.assertEqual(finance.direction(dict(prior=None, current=0)), "補足に比較なし")

    def setUp(self):
        t = self.trial = runner.DebateRunTests()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.args.conditions = t.args.financial_context = True
        facts = check([prior(OP="-40312"), filing(OP="76021", SigChgInC="true")])
        facts["actual"]["check"] = [dict(end="2025-03-31", field="OP")]
        item = dict(code="12340", name="試験会社", amounts=facts)
        self.source = dict(date=t.day, source=t.spec["source"], companies={"S01": item}, latest=False)
        location = patch.object(finance.windows, "root_dir", return_value=t.root)
        self.addCleanup(location.stop)
        location.start()
        patcher = patch.object(finance.windows, "inspect", return_value=dict(snapshots=[self.source]))
        self.addCleanup(patcher.stop)
        self.inspect = patcher.start()

    def test_add_only_to_last_eight_no_identifiers_or_other_finance_answers(self):
        t = self.trial
        calls = []

        def answer(model, task):
            calls.append(task)
            return t.answer(model, task)

        t.connect.return_value = t.config, answer
        self.assertEqual(t.start(27)["fresh"], 27)
        t.args.financial_context = False
        with self.assertRaises(ValueError):
            t.start(32)
        t.args.financial_context = True
        self.assertEqual(t.start(32)["fresh"], 5)
        self.assertEqual(t.start(32)["fresh"], 0)
        self.assertEqual(len(calls), 32)
        self.assertTrue(all(finance.KEY not in task["prompt"] for task in calls[:24]))
        for task in calls[24:]:
            prompt = task["prompt"]
            row = json.loads(prompt.split("\n資料 ")[1].split("\n")[0])["S01"]
            self.assertIn("営業赤字から黒字へ転換", row[finance.KEY]["前年同期と金額比較"])
            self.assertIn("比較の注意", row[finance.KEY])
            for word in ("12340", "試験会社", "DiscNo", "40312", "76021", "2025", "2026", "円"):
                self.assertNotIn(word, prompt)
            for key in ("自分の初回", "相手の初回"):
                if key in row:
                    self.assertEqual(set(row[key]), set(changes.FIELDS))
            fields = task["schema"]["properties"]["S01"]["properties"]
            for key, seq in finance.OPTIONS.items():
                self.assertEqual(fields[key]["enum"], list(seq[::-1] if task["name"] == "reverse" else seq))

        del t.args.financial_context
        bundle = changes.prepare(t.args)
        result, fresh = changes.conduct(bundle)
        plan, data = bundle[2][t.day]
        self.assertEqual(fresh, 0)
        self.assertEqual(plan["instructions"], digest(changes.guide(plan)))
        saved = plan["financial_context"]
        for actors in result["rounds"].values():
            for rows in actors.values():
                rows["S01"].update(saved["S01"]["answers"])
        result["rounds"]["self"]["peer"]["S01"]["営業実績の符号"] = "黒字から赤字"
        checks = finance.audit(data, saved, result["rounds"])["S01"]
        self.assertEqual([r["wrong"] for r in checks if r["wrong"]], [["営業実績の符号"]])
        self.assertIn("8回答中1回答に読み違い", view.financial("S01", data["S01"], result,
                                                         saved["S01"]["answers"], checks))
        self.assertIn("一致したのは7回答", view.summary(data, {"S01": checks}))
        self.assertIn("すべて一致したのは0社", view.summary(data, {"S01": checks}))
        self.assertEqual(t.start(0)["fresh"], 0)

    def test_empty_supplement_is_not_a_hit(self):
        t = self.trial
        self.source["companies"]["S01"]["amounts"] = {}
        self.assertEqual(t.start(32)["state"], "complete")
        bundle = changes.prepare(t.args)
        spec, data = bundle[2][t.day]
        result, _ = changes.conduct(bundle)
        checks = finance.audit(data, spec["financial_context"], result["rounds"])
        self.assertIn("集計は保留", view.summary(data, checks))
        self.assertNotIn("一致したのは", view.summary(data, checks))

    def test_changed_period_or_company_stops_before_any_of_the_eight(self):
        t = self.trial
        t.args.conditions = False
        with self.assertRaises(ValueError):
            t.start(32)
        t.connect.assert_not_called()
        t.args.conditions = True
        t.start(24)
        for alter in (lambda s: s.update(source="changed"), lambda s: s.update(date="2026-02-04"),
                      lambda s: s.update(latest=True), lambda s: s["companies"]["S01"].update(code="88880"),
                      lambda s: s["companies"]["S01"].update(name="別の会社"), lambda s: s["companies"].clear()):
            other = deepcopy(self.source)
            alter(other)
            self.inspect.return_value = dict(snapshots=[other])
            with self.assertRaises(ValueError):
                t.start(8)
        self.assertEqual(t.count, 24)
        self.inspect.return_value = dict(snapshots=[self.source])
        self.assertEqual(t.start(1)["fresh"], 1)
        self.source["companies"]["S01"]["amounts"]["actual"]["pairs"]["OP"]["current"] += 1
        with self.assertRaises(ValueError):
            t.start(7)
        self.assertEqual(t.count, 25)
