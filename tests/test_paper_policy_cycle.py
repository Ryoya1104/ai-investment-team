"""架空の取得から20日採点まで。3役の回答後、日次確定直前の中断を含む。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import cloud_preview
import light_fins
import light_schedule
import paper_book as book
import paper_daily
import paper_policy_ai as ai
import paper_policy_attribution as attribution
import paper_policy_cost as cost
import paper_policy_calendar as calendar
import paper_policy_forward as forward
import paper_policy_health as health
import paper_policy_weeks as weeks
import paper_policy_risk as risk
import paper_policy_disclosures as notices
from swing.synthetic import make_market


class Market(cloud_preview.Fixture):
    def __init__(self):
        super().__init__()
        # 固定乱数のうち、保有、未成立、最終日注文を含む5社と比較ETFだけを残す。
        market = make_market(30, 170, seed=5)
        self.market = {c: market[c] for c in ("10140", "10840", "10910", "11260", "12030", "13060")}
        self.dates = {b.date: i for i, b in enumerate(self.market["13060"])}

    def announcements(self):
        current, _, prior = super().announcements()
        return [dict(row, Code=code, DiscNo=code+row["DiscDate"].replace("-", ""))
                for code in self.market if code != "13060" for row in (current, prior)]


def respond(model, job):
    reply = {}
    for label, options in job["schema"]["properties"].items():
        values = options["enum"]
        reply[label] = next((v for v in values if job["name"] == "lead" and v.startswith("候補 ")), values[0])
    return dict(text=json.dumps(reply), ms=1, reported_model=None,
                input_tokens=10, output_tokens=1, cached_input_tokens=0)


class CycleTest(TestCase):
    @patch("subprocess.run", side_effect=AssertionError)
    @patch("urllib.request.OpenerDirector.open", side_effect=AssertionError)
    def test_interruption_recovery_and_scored_reports(self, network, subprocess_run):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        api = Market()
        dates = list(api.dates)[149:]
        args = SimpleNamespace(action="lock", home=base/"home", root=base/"light",
                               out=base/"study", sha=None, start=dates[0])
        runner = Mock(side_effect=respond)
        login = Mock(return_value=("fixture", runner))

        def process():
            return paper_daily.process(args.root, args.home, args.start, now=lambda: api.now,
                                       login=login, client=lambda: api)[0]

        for i, day in enumerate(dates):
            api.now = book.moment(day, 21)
            api.day = day
            run = light_schedule.job(args.root, factory=lambda: api, clock=lambda: api.now,
                                     first=api.now.date(), min_stocks=5)
            self.assertEqual(run["status"], "ok")
            with patch("team_session.datetime") as clock:
                clock.now.return_value = api.now
                if i == 4:
                    with patch.object(paper_daily, "commit", side_effect=InterruptedError):
                        with self.assertRaises(InterruptedError):
                            process()
                    self.assertEqual(runner.call_count, 3)
                    self.assertEqual(health.inspect(args, api.now)["waiting"]["day"], day)
                    login.side_effect = AssertionError("保存済みの3回答があるのに再依頼")
                ledger = process()
                self.assertEqual(len(ledger), i+1)
                self.assertEqual(ledger[-1]["date"], day)
                self.assertIn(ledger[-1]["calls"], (0, 3))
                self.assertEqual(runner.call_count, sum(r["calls"] for r in ledger))
                self.assertEqual(process(), ledger)
                login.side_effect = None
            if i == 0:
                args.sha = forward.run(args, api.now)["sha"]
            else:
                state = health.inspect(args, api.now)
                self.assertEqual(state["recorded"], i)
                self.assertEqual(state["status"], "ready" if i == 20 else "waiting")

        args.runs = True
        audited = health.inspect(args, api.now)
        self.assertEqual(audited["status"], "ready")
        self.assertEqual([r["state"] for r in audited["runs"].values()], ["checked"]*20)
        args.action = "score"
        score = forward.run(args, api.now)
        self.assertFalse(score["incomplete_coverage"])
        saved, rows = attribution.verified(args, api.now)
        details = attribution.describe(saved, rows)["total"]
        self.assertEqual(details["delta_yen"], score["primary"]["delta"])
        self.assertEqual(details["outcomes"]["value"]["holding"], 1)
        week = ai.analyze(saved)["policies"]["value"]["single"]["total"]
        self.assertEqual((week["unfilled"], week["pending"]), (1, 1))
        self.assertAlmostEqual(week["added_profit"], 2361.32405, places=4)
        costs = cost.analyze(saved, 5, 30, 100)
        self.assertAlmostEqual(costs["primary"]["net_gap_yen"], -2294.81013, places=4)
        self.assertEqual(runner.call_count, 18)
        self.assertEqual(login.call_count, 6)
        args.demo = False
        inputs = weeks.material(args, api.now)
        sensitivity = weeks.analyze(*inputs)
        horizon = calendar.schedule_days(args, *inputs)
        alternative = calendar.analyze(*inputs, horizon)
        self.assertEqual(alternative["excluded"], {})
        self.assertEqual(alternative["primary"], score["primary"])
        # 保存済みの選考と異なる予定を使わない。
        firm = next(f for sample in inputs[1] for f in sample[3].values())
        with patch.dict(firm, schedule="2099-01-01"), self.assertRaises(ValueError):
            calendar.schedule_days(args, *inputs)
        losses = risk.analyze(*inputs)
        self.assertEqual(losses["primary"]["net_delta"], score["primary"]["delta"])
        self.assertEqual(losses["accounts"]["value"]["lead"]["total"]["closed"], 1)
        pair = sensitivity["policies"]["value"]["single"]
        self.assertEqual(pair["delta"], week["net"])
        self.assertEqual(len(pair["weeks"]), 5)
        self.assertIsNone(pair["min_remaining"])
        # 同じ帳簿でも夜間版の有無を区別し、複数の開示で損益を重複させない。
        evening = notices.inspect(args.root, losses, inputs[1])
        self.assertEqual(len(evening["unverified_days"]), 4)
        for held in evening["unverified_days"]:
            received = book.moment(dates[dates.index(held)+1], 7)
            saved = light_fins.as_of(args.root, held, book.moment(held, 23))
            client = Mock()
            client._get.return_value = saved["rows"]
            light_fins.capture(client, args.root, held, clock=lambda: received)
        overnight = notices.inspect(args.root, losses, inputs[1])
        self.assertEqual(overnight["unverified_days"], [])
        self.assertNotEqual(overnight["receipts_sha"], evening["receipts_sha"])
        group = overnight["accounts"]["value"]["lead"]["groups"]["reported"]
        self.assertEqual((group["orders"], group["multiple"]), (1, 1))
        self.assertEqual(group["net"], losses["accounts"]["value"]["lead"]["total"]["net"])
        # 起動時刻も照合時刻も同じでも、別の起動記録に差し替えられたら検出する。
        run_path = args.root/"runs"/health.stamp_id(api.now)/(dates[-1]+".json")
        run["calls"] += 1
        run_path.write_text(json.dumps(run), encoding="utf8")
        changed = health.inspect(args, api.now)
        self.assertEqual(changed["status"], "attention")
        self.assertEqual(changed["runs"][dates[-1]]["state"], "unconfirmed")
        network.assert_not_called()
        subprocess_run.assert_not_called()
