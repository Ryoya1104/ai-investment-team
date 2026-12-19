from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import light_day
import light_roster
import paper_book as book
import paper_policy_forward as forward
from swing.forward import digest
from swing.record_store import save_once
from swing.synthetic import make_market
from tests.test_light_schedule import Demo


def prepare(base):
    api = Demo()
    api.market = make_market(3, 171, seed=5)
    api.dates = {b.date: i for i,b in enumerate(api.market[light_day.BENCHMARK_CODE])}
    days = list(api.dates)[149:]
    args = SimpleNamespace(action="lock", home=base/"home", root=base/"light",
                           out=base/"study", sha=None, start=days[0])
    now = book.moment(days[0], 21)
    calendar = api._get("/markets/calendar", {"from":days[0], "to":(now+timedelta(days=45)).date().isoformat()})
    item = dict(date=days[0], sessions=calendar)
    save_once(args.home/"calendar", days[0], dict(item, checksum=digest(item)), indent=2)
    prior = record(args, days, 0, None)
    return args, days, api, prior


def record(args, days, i, prior):
    day = days[i]
    now = book.moment(day, 21)
    snapshot = dict(date=day, version=4, stage="light_research", labels={},
                    budget=dict(capital=300000, risk_pct=2, positions=1, earnings_days=3),
                    report=dict(day=day, cutoff=now.isoformat(), rows={}, model_calls=0))
    save_once(args.home/"sessions"/day/"inputs", day, dict(snapshot, checksum=digest(snapshot)), indent=2)
    wallet = book.balance(300000)
    return book.commit(args.home, prior, day, days[i+1], wallet, now, "候補なし", source=digest(snapshot),
                       alternatives={k:dict(account=wallet, order=None, reason="候補なし") for k in ("rule","single")})


def populate(args, days, api, prior):
    for i, day in enumerate(days[1:-1], 1):
        api.now = book.moment(day, 19)
        calendar = api._get("/markets/calendar", {
            "from":(api.now-timedelta(days=249)).date().isoformat(), "to":day})
        light_day.collect(api, args.root, clock=lambda: api.now, min_stocks=3)
        light_roster.audit(api, args.root, day, calendar, lambda: api.now, 3)
        prior = record(args, days, i, prior)


class PolicyForwardTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.args, self.days, self.api, self.prior = prepare(Path(tmp.name))
        self.start = book.moment(self.days[0], 22)
        self.end = book.moment(self.days[-2], 22)

    def lock(self):
        result = forward.run(self.args, self.start)
        self.args.sha = result["sha"]
        self.assertEqual((result["first"],result["last"]), (self.days[1],self.days[-2]))

    def test_boundary_and_isolation(self):
        with self.assertRaises(ValueError):
            forward.run(self.args, book.moment(self.days[1], 9))
        with self.assertRaises(ValueError):
            forward.run(self.args, self.start - timedelta(hours=2))
        with patch.object(self.args, "out", self.args.home/"other"), self.assertRaises(ValueError):
            forward.run(self.args, self.start)
        self.lock()
        with self.assertRaises(ValueError):
            forward.run(self.args, self.start)

    def test_early_and_wrong_receipt_never_load_prices(self):
        self.lock()
        with patch("light_study.inputs", side_effect=AssertionError), patch("paper_policy_replay.compare", side_effect=AssertionError):
            self.args.action = "check"
            self.assertEqual(forward.run(self.args, self.end)["recorded"], 0)
            with patch.object(self.args, "sha", "0"*64), self.assertRaises(ValueError):
                forward.run(self.args, self.end)
            with patch("paper_policy_forward.sources", return_value={}), self.assertRaises(ValueError):
                forward.run(self.args, self.end)
            self.args.action = "score"
            with self.assertRaises(ValueError):
                forward.run(self.args, self.end)
        self.assertFalse((self.args.out/"score").exists())

    def test_calendar_change_and_missed_session(self):
        self.lock()
        self.args.action = "check"
        days = self.days[:2] + self.days[3:]
        record(self.args, days, 1, self.prior)
        with self.assertRaisesRegex(ValueError, "営業日"):
            forward.run(self.args, self.end)
        path = self.args.home/"calendar"/(days[0]+".json")
        data = forward.read(path)
        data["sessions"][1]["HolDiv"] = 0
        path.write_text(forward.json.dumps(data))
        with self.assertRaisesRegex(ValueError, "営業日表"):
            forward.run(self.args, self.end)

    def test_complete_replay_and_changed_prices(self):
        self.lock()
        populate(self.args, self.days, self.api, self.prior)
        def snapshot():
            return {p: p.stat().st_mtime_ns for root in (self.args.home, self.args.root)
                    for p in root.rglob("*") if p.is_file()}
        before = snapshot()
        self.args.action = "check"
        self.assertEqual(forward.run(self.args, self.end)["status"], "ready")
        self.args.action = "score"
        with patch("subprocess.run", side_effect=AssertionError), patch("urllib.request.OpenerDirector.open", side_effect=AssertionError):
            result = forward.run(self.args, self.end)
            self.assertEqual(result["primary"]["status"], "no_fills")
            self.assertEqual(result, forward.run(self.args, self.end))
        self.assertEqual(before, snapshot())
        score, = (self.args.out/"score").glob("*.json")
        original = score.read_bytes()
        (self.args.root/"bars"/(self.days[1]+".json")).write_text("{}")
        with self.assertRaises((ValueError, KeyError)):
            forward.run(self.args, self.end)
        self.assertEqual(original, score.read_bytes())
