import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import paper_policy_replay as policy


class PolicyTest(TestCase):
    def test_carry_across_downturn_and_defer_last_order(self):
        rows = list(policy.demo())
        result = policy.compare(rows)
        self.assertEqual([r["regime"] for r in result["days"]], ["上昇", "下落", "横ばい", "上昇"])
        for key in ("value", "switch"):
            account = result["accounts"][key]["lead"]
            self.assertEqual(account["orders"][0]["fill"], rows[1][0])
            self.assertEqual(account["orders"][0]["sell"], 88)
            self.assertAlmostEqual(account["orders"][0]["pnl"], -1209.4)
            self.assertTrue(account["pending"])
        self.assertEqual(result["accounts"]["value"]["lead"]["unfilled"], 1)
        self.assertEqual(result["accounts"]["switch"]["lead"]["unfilled"], 0)
        self.assertEqual(result["days"][2]["switch"], [])

    def test_missing_answers_and_expired_day_do_not_create_ai_orders(self):
        rows = list(policy.demo())
        rows[0] = (*rows[0][:4], None, False)
        rows[1] = (*rows[1][:-1], True)
        result = policy.compare(rows)
        self.assertEqual(result["missing_answers"], [rows[0][0]])
        self.assertEqual(result["expired"], [rows[1][0]])
        self.assertEqual(result["accounts"]["value"]["rule"]["orders"][0]["signal"], rows[0][0])
        self.assertFalse(result["accounts"]["value"]["single"]["orders"])
        self.assertEqual(result["accounts"]["value"]["lead"]["orders"][0]["signal"], rows[2][0])

    def test_boundaries_and_invalid_inputs(self):
        rows = list(policy.demo())
        with self.assertRaises(ValueError):
            policy.compare(rows[:1]+rows[2:])
        day, _, market, firms, _, _ = rows[0]
        screen = firms["S01"]["screen"]
        screen.update(stop=97, limit=100)
        chosen = policy.select(firms, market, "横ばい")
        self.assertEqual(list(chosen["switch"]), ["S01"])
        self.assertEqual(list(chosen["value"]), ["S01"])
        screen.update(stop=96.99)
        self.assertEqual(policy.select(firms, market, "横ばい")["switch"], {})
        self.assertEqual(policy.select(firms, market, "下落")["switch"], {})
        market[policy.BENCH].pop()
        with self.assertRaises(ValueError):
            policy.compare(rows)

    def test_cli_offline_and_deterministic(self):
        with patch("subprocess.run", side_effect=AssertionError), \
                patch("urllib.request.OpenerDirector.open", side_effect=AssertionError), \
                redirect_stdout(StringIO()) as output:
            policy.main(["--demo"])
        result = json.loads(output.getvalue())
        self.assertEqual(result["model_calls"], 0)
        self.assertEqual(result["stage"], "synthetic")
        self.assertEqual(result["accounts"], policy.compare(policy.demo())["accounts"])

    def test_saved_journal_cli_reuses_three_responses_without_writing(self):
        with TemporaryDirectory() as tmp:
            root, home = Path(tmp)/"light", Path(tmp)/"paper"
            row = fixture(root, home)
            self.assertEqual(row["calls"], 3)
            def files():
                return {p: p.stat().st_mtime_ns for p in Path(tmp).rglob("*") if p.is_file()}
            before = files()
            with patch("subprocess.run", side_effect=AssertionError), \
                    patch("urllib.request.OpenerDirector.open", side_effect=AssertionError), \
                    redirect_stdout(StringIO()) as output:
                policy.main(["--root", str(root), "--home", str(home), "--start", row["date"]])
            result = json.loads(output.getvalue())
            self.assertEqual(result["days"][0]["value"], ["S01", "S02"])
            self.assertEqual(result["missing_answers"], [])
            self.assertEqual(before, files())
            row["source"] = "wrong"
            with self.assertRaises(ValueError):
                list(policy.inputs(root, home, [row]))


def fixture(root, home):
    import cloud_preview
    import light_schedule
    import paper_daily

    api = cloud_preview.Fixture()
    day = api.day
    run = light_schedule.job(root, factory=lambda: api, clock=lambda: api.now,
                             first=api.now.date(), min_stocks=30)
    audit, coverage, sha = policy.light_study.inputs(root, day)
    market, _ = policy.light_study.market(root, day, audit, coverage)
    study = policy.light_study.read_saved(root, day, sha)

    def respond(model, job):
        reply = {k: options["enum"][0] for k, options in job["schema"]["properties"].items()}
        return dict(text=json.dumps(reply), ms=1, reported_model=None,
                    input_tokens=10, output_tokens=1, cached_input_tokens=0)

    wallets = {arm: policy.book.balance(300000) for arm in policy.paper_trio.ARMS}
    with patch("team_session.datetime") as clock:
        clock.now.return_value = api.now
        return paper_daily.decide(root, home, day, "2024-08-01", None, wallets, market, study,
                                  run, lambda: api.now, lambda: ("fixture", respond))
