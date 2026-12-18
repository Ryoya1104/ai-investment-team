from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from paper_book import RULES
from paper_trio import ARMS
import session_accounts as accounts
from session_features import NAMES
from session_prices import checked, lock
from session_switch import POLICY
import session_weekly_effects as effects
from swing.forward import digest
from tests.test_session_accounts import fixture


def sample(root):
    pool, quotes, _ = fixture([(99,103,97,100), (100,104,98,103), (92,94,87,92)])
    days = ["2026-01-08", "2026-01-09", "2026-01-13"]
    code = "33330"
    firm = next(iter(pool["periods"].values()))[0]
    market = {d: {code: dict(q[code], date=d, value=120000000)} for d,q in zip(days, quotes.values())}
    prices = dict(prices=market)
    lock(root/"prices.json", prices)
    cases = [{"id": i} for i in (1, 2)]
    periods = {d: [dict(firm, evidence=digest(c))] for d,c in zip(days, cases)}
    periods[days[-1]] = []
    pool = dict(prices=digest(prices), cases={digest(c): c for c in cases}, calendar=days, periods=periods)
    lock(root/"pool.json", pool)
    logs = [dict(mock=i) for i in range(3)]
    answers = {digest(c): {"分析": {"評価": "候補"}, "統括": {"評価": "候補" if i else "見送り"}}
               for i,c in enumerate(cases)}
    folder = root/"answers"/"000"
    folder.mkdir(parents=True)
    lock(folder/"classified.json", dict(rows=answers, logs=logs))
    base = dict(pool=digest(pool), proof=digest([logs, answers]), calls=3, rules=RULES,
                first=days[0], last=days[-1], sessions=3)
    lock(root/"all-sessions.json", base)
    tape = {d: dict(five=n, primary="上昇" if n else "横ばい") for d,n in zip(days, (2,0,0))}
    features = {d: {code: dict(checks=dict(value=True, risk=False), values=dict(market5=tape[d]["five"]))}
                if periods[d] else {} for d in days}
    lock(root/"entry-features.json", dict(source=digest(pool), names=NAMES, rows=features))
    reports = {}
    for name in ("value", "switch"):
        selected = dict(periods)
        if name == "switch":
            selected[days[1]] = []
        group = dict(pool, periods=selected)
        arms = {a: accounts.report(accounts.simulate(a, group, market, answers)) for a in ARMS}
        reports[name] = dict(arms={a: dict(net=r["net"]) for a,r in arms.items()}, orders=arms["lead"]["orders"])
    for name in ("entry-study", "entry-detail"):
        base = dict(source=digest(base))
        lock(root/(name+".json"), base)
    prior = dict(source=digest(base), market=tape, results=dict(full=dict(accounts=dict(value=reports["value"]))))
    lock(root/"joint-market.json", prior)
    lock(root/"switch.json", dict(source=digest(prior), policy=POLICY, rules=RULES,
                                  first=days[0], last=days[-1], results=dict(full=dict(accounts=reports))))


class WeeklyEffectTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        sample(self.root)

    def test_weekly_changes_reconcile_and_no_fills_hold(self):
        report = effects.run(self.root)
        delta = report["value"]["versus"]["single"]
        self.assertEqual(delta["status"], "compared")
        self.assertEqual((delta["better"], delta["worse"]), (1, 1))
        self.assertEqual(delta["best_week"], "2026-W03")
        self.assertEqual(delta["without_best"], -295)
        self.assertAlmostEqual(delta["delta"], 600.5)
        self.assertEqual((delta["lead_only"], delta["control_only"]), (1,1))
        self.assertEqual(report["switch"]["versus"]["rule"]["status"], "no_fills")
        first, second = report["value"]["accounts"]["single"]["weeks"].values()
        self.assertEqual((first["fees"], second["fees"]), (5, 4.6))
        self.assertTrue(first["holding"])

    def test_changed_saved_classification_or_rule_stops(self):
        for rel, field in (("answers/000/classified.json", "logs"), ("entry-features.json", "source")):
            path = self.root/rel
            original = checked(path)
            path.unlink()
            lock(path, dict(original, **{field: ["other"]*3}))
            with self.assertRaises(ValueError):
                effects.run(self.root)
            path.unlink()
            lock(path, original)

    def test_same_fills_and_one_week_do_not_imply_selection_effect(self):
        row = dict(orders=[dict(signal="2026-01-05", code="33330", fill="2026-01-06")],
                   weeks={"2026-W02": dict(net=55)}, net=55)
        result = effects.contrast(row, row)
        self.assertEqual(result["status"], "identical_fills")
        self.assertEqual(result["tied"], 1)
        self.assertIsNone(result["without_best"])
        with self.assertRaises(ValueError):
            effects.contrast(row, dict(row, net=54))

    def test_cli_does_not_reissue_or_write(self):
        before = {p:p.stat().st_mtime_ns for p in self.root.rglob("*")}
        with patch("session_judge.one", side_effect=AssertionError), redirect_stdout(StringIO()) as stream:
            effects.main(["--out", str(self.root)])
        self.assertEqual(json.loads(stream.getvalue())["model_calls"], 0)
        self.assertEqual(before, {p:p.stat().st_mtime_ns for p in self.root.rglob("*")})
