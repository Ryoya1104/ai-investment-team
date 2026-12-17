import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import paper_book as book
import paper_trio as trio
import paper_trio_history as history
from swing.forward import digest
from tests.test_paper import bars
from tests.test_paper_daily import DAY, TOMORROW, FIRST, FIRM, previous

CASE = dict(signs={"T1": 1, "B3": -1}, missing={"news": "no_recent"}, gate="passed")


def context(cases):
    return dict(date=DAY, model=book.RULES["model"], cases_sha256=digest(cases))


def answer(job):
    choices = job["schema"]["properties"]
    return json.dumps({k: v["enum"][1] for k, v in choices.items()})


class TrioTest(unittest.TestCase):
    def test_five_days_strict_cap_and_replay(self):
        with TemporaryDirectory() as folder:
            out = Path(folder)
            cases = {"S01": CASE}
            plan = context(cases)
            calls = []

            def runner(model, job):
                self.assertIn("5営業日", job["prompt"])
                self.assertNotIn("数週間", job["prompt"])
                calls.append(job["name"])
                return dict(text=answer(job), ms=1, reported_model=None, input_tokens=10,
                            output_tokens=1, cached_input_tokens=0)

            result, used = trio.evaluate(out, plan, cases, 3, runner)
            self.assertEqual(tuple(calls), trio.ROLES)
            self.assertEqual(used, 3)
            self.assertEqual(result["comparison"]["single"], "S01")
            self.assertEqual(result["comparison"]["lead"], "留保")
            self.assertEqual(trio.evaluate(out, plan, cases), (result, 0))
            with self.assertRaises(ValueError):
                trio.evaluate(out, plan, cases, 4, runner)
            with self.assertRaises(ValueError):
                trio.evaluate(out, plan, {"S01": dict(CASE, signs={})})

    def test_malformed_reply_and_forbidden_choice(self):
        for reply in ["", "{}", '{"S01":"候補 B3"}', '{"S01":"保留","S01":"保留"}']:
            with self.assertRaises(trio.session.Pending):
                trio.classify({"S01": CASE}, lambda _: reply)
        with self.assertRaises(ValueError):
            trio.classify({"S01": dict(CASE, gate="unknown_schedule")}, answer)

    def test_accounts_carry_and_own_cash(self):
        accounts = dict(rule=book.balance(300000), single=book.balance(9000), lead=book.balance(300000))
        firm = dict(FIRM)
        market = {"33330": bars([FIRST])}
        rows = {"S01": {"分析": {"評価": "候補"}, "統括": {"評価": "保留"}}}
        result = {a: trio.allocate(a, accounts[a], DAY, {"S01": firm}, rows, market) for a in trio.ARMS}
        self.assertIsNotNone(result["rule"]["order"])
        self.assertIsNone(result["single"]["order"])
        self.assertIsNone(result["lead"]["order"])
        market["33330"] = bars([FIRST, (101, 105, 89, 93)])
        settled = {a: trio.advance(dict(s, next=TOMORROW), TOMORROW, market) for a,s in result.items()}
        self.assertAlmostEqual(settled["rule"]["pnl"], -1009.5)
        self.assertEqual(settled["single"]["cash"], 9000)
        self.assertEqual(settled["lead"]["cash"], 300000)
        held = book.balance(200000, active=previous()["order"])
        self.assertIsNone(trio.allocate("rule", held, DAY, {"S01": firm}, rows, market)["order"])

    def test_same_rank_and_abstention(self):
        rows = {"S01": {"分析": {"評価": "保留"}, "統括": {"評価": "候補"}},
                "S02": {"分析": {"評価": "候補"}, "統括": {"評価": "候補"}}}
        self.assertEqual([trio.pick(rows, rows, a) for a in trio.ARMS], ["S01", "S02", "S01"])
        self.assertEqual(trio.pick(rows, [], "lead"), "留保")

    def test_exit_counted_only_once_across_months(self):
        series = bars([FIRST, (101, 105, 89, 93)] + [(100,101,99,100)]*10)
        calendar = [b.date for b in series]
        market = {b.date:{b.code:b} for b in series}
        periods = {DAY:[dict(FIRM,id="S01")], calendar[6]:[]}
        rows = {"S01":{"分析":{"評価":"候補"}, "統括":{"評価":"候補"}}}
        result = history.simulate(dict(calendar=calendar), periods,
                                  dict(state="complete",comparison=dict(rows=rows)), market)
        for arm in trio.ARMS:
            self.assertEqual(result[arm]["trades"],1)
            self.assertEqual(result[arm]["months"][1]["pnl"],0)
            self.assertAlmostEqual(result[arm]["net"],-1009.5)

    def test_original_ledger_and_invalid_alternative(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            row = book.commit(path, None, DAY, TOMORROW, book.balance(300000), book.moment(DAY,21),"見送り")
            row.update(rules=book.LEGACY, calls=11)
            row.pop("checksum")
            (path/"journal"/(DAY+".json")).write_text(json.dumps(dict(row,checksum=digest(row))), encoding="utf8")
            self.assertEqual(book.history(path,DAY)[0]["calls"],11)
            with self.assertRaises(ValueError):
                book.commit(path, None, DAY, TOMORROW, book.balance(300000), book.moment(DAY,21),"見送り", calls=4)
            with self.assertRaises(ValueError):
                book.validate_alternatives(dict(row, rules=book.RULES, alternatives={"rule": {}}))
