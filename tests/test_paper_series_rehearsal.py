from unittest import TestCase
from unittest.mock import patch

import paper_series_rehearsal as rehearsal


class RehearsalTest(TestCase):
    @patch("socket.socket.connect", side_effect=AssertionError)
    @patch("subprocess.run", side_effect=AssertionError)
    def test_two_locks_synthetic_recovery_and_weekly_replay(self, launch, connect):
        data = rehearsal.run(precommit=True)
        self.assertEqual(data["holdout"]["comparable"], {"value": True, "switch": False})
        self.assertEqual(data["holdout"]["status"], "verified")
        self.assertEqual(data["holdout"]["result"]["versus_value"], 1121.83783)
        self.assertEqual(data["sessions"], 40)
        self.assertEqual(data["model_calls"], 0)
        self.assertEqual(data["attention"], [])
        self.assertEqual([p["recovered"] for p in data["periods"]], [1, 1])
        self.assertEqual(sum(r["checked"] for r in data["weekly"]["runs"].values()), 38)
        self.assertEqual(data["weekly"]["runs"]["2024-W35"]["recovered"], 1)
        incidents = data["weekly"]["incidents"]
        self.assertEqual(list(incidents), ["2024-W32", "2024-W35"])
        self.assertEqual(sum(day["errors"] for day in incidents["2024-W35"].values()), 1)
        self.assertIn("未完了1回", rehearsal.render(data))
        self.assertEqual(data["calendar"]["deltas"], [0, 73.99345])
        self.assertEqual(data["ai"]["value"]["single"]["ai_difference"], 140)
        fixed = data["precommitted"]
        self.assertEqual(fixed["stage"], "precommitted")
        self.assertEqual(fixed["tests"][0]["first"], "2024-08-29")
        self.assertEqual(fixed["net_yen"], -817.32967)
        self.assertEqual(fixed["worst_period_drawdown_pct"], 0.272)
        self.assertIn("事前固定した方式の評価", rehearsal.render(data))
        self.assertEqual(fixed["ai"]["rule"]["total"], -100)
        self.assertEqual(fixed["ai"]["single"]["total"], -787.32967)
        selected = data["weekly"]["selected_ai"]["single"]
        self.assertEqual(selected["weeks"]["2024-W35"]["periods"], 1)
        self.assertEqual(selected["weeks"]["2024-W35"]["added_loss"], -717.32967)
        self.assertEqual(selected["replay"]["weeks"]["2024-W35"]["remaining"], -70)
        self.assertNotIn("2024-W34", selected["weeks"])
        self.assertIn("第2期に無約定あり", rehearsal.render(data))
        walk = data["walk_forward"]
        self.assertEqual(walk["net_yen"], -817.32967)
        self.assertEqual(walk["versus_value"], 1121.83783)
        self.assertFalse(walk["comparable_switch"])
        self.assertIn("第2期 相場切替", rehearsal.render(data))
        trials = data["weekly"]["without_recovery"]["value"]["lead"]
        self.assertEqual(trials[0]["delta"], 0)
        self.assertEqual(trials[1]["delta"], -717.32967)
        self.assertEqual(trials[1]["skipped_orders"], ["2024-08-29"])
        self.assertEqual(trials[1]["changed_fills"], ["2024-08-30"])
        self.assertEqual(trials[1]["net_yen"], -1221.83783)
        self.assertIn("直接 -717.33円", rehearsal.render(data))
        fees = data["sensitivity"]
        self.assertEqual(fees["calendar"]["rates"]["5"]["deltas"], [0, -45.44075])
        self.assertEqual(fees["calendar"]["rates"]["10"], data["calendar"])
        self.assertIsNone(fees["calendar"]["reversed_total"])  # 第1期が同一約定
        self.assertEqual(fees["filtered_switch"]["minimum_remaining"], 1064.20082)
        self.assertIn("5bp -45.44円 → 10bp +73.99円", rehearsal.render(data))
        calendar = data["weekly"]["calendar"]
        self.assertEqual(calendar["gross"], -164.87495)
        self.assertEqual(calendar["fee_delta"], -238.8684)
        self.assertEqual(calendar["weeks"]["2024-W38"]["net"], 73.99345)
        self.assertIn("売買費用差 -238.87円", rehearsal.render(data))
        switch = data["weekly"]["filtered_switch"]
        self.assertEqual(switch["weeks"]["2024-W35"]["periods"], 2)
        self.assertEqual(switch["best_weeks"], ["2024-W34"])
        self.assertEqual(switch["replay"]["weeks"]["2024-W34"]["remaining"], 1121.83783)
        self.assertIn("1週ずつ対照へ戻した最小差 +1,121.84円", rehearsal.render(data))
        ai = data["weekly"]["ai"]["value"]["single"]
        self.assertEqual(ai["weeks"]["2024-W35"]["periods"], 2)
        self.assertEqual(ai["replay"]["weeks"]["2024-W35"]["remaining"], -4218.82764)
        self.assertIn("比較保留", rehearsal.render(data))
        launch.assert_not_called()
        connect.assert_not_called()

    @patch("socket.socket.connect", side_effect=AssertionError)
    @patch("subprocess.run", side_effect=AssertionError)
    def test_recovered_collection_can_still_expire_at_next_open(self, launch, connect):
        data = rehearsal.run(late=True)
        self.assertEqual(data["attention"], ["2024-08-29"])
        self.assertEqual([p["expired"] for p in data["periods"]], [0, 1])
        # 通常の試験で第2期初日の新規だけを除いた事後再生と同じ期末値になる。
        self.assertEqual(data["periods"][1]["filtered_yen"], -1221.83783)
        row = data["weekly"]["incidents"]["2024-W35"]["2024-08-29"]
        self.assertEqual((row["state"], row["errors"], row["issues"]), ("recovered", 1, ["expired"]))
        self.assertIsNone(data["walk_forward"])
        self.assertIsNone(data["weekly"]["without_recovery"])
        self.assertIsNone(data["weekly"]["filtered_switch"]["replay"]["minimum_remaining"])
        self.assertFalse(data["filtered_switch"]["comparable"])
        self.assertIsNone(data["sensitivity"]["filtered_switch"]["minimum_remaining"])
        self.assertIn("期限後確定", rehearsal.render(data))
        self.assertIn("復旧日の検算は保留", rehearsal.render(data))
        launch.assert_not_called()
        connect.assert_not_called()

    @patch("socket.socket.connect", side_effect=AssertionError)
    @patch("subprocess.run", side_effect=AssertionError)
    def test_two_prospective_periods_and_shared_decision_week(self, launch, connect):
        data = rehearsal.run(register=True)
        self.assertEqual([p["recovered"] for p in data["periods"]], [1, 1, 1])
        fixed = data["precommitted"]
        self.assertEqual([r["source"] for r in fixed["tests"]], [r["source"] for r in data["holdouts"]])
        self.assertEqual([r["versus_value"] for r in fixed["tests"]], [1121.83783, -54.32799])
        self.assertEqual(fixed["net_yen"], -188.04597)
        value = fixed["robustness"]["value"]
        self.assertEqual(value["minimum_remaining"], -82.52794)
        self.assertEqual(value["rates"]["10"]["reversed_without"], [2])
        self.assertIsNone(fixed["robustness"]["switch"]["minimum_remaining"])
        self.assertIn("第2期の除外で符号反転", rehearsal.render(data))
        agreed = data["weekly"]["agreement"]
        self.assertEqual(agreed["stage"], "precommitted")
        self.assertIn("事前登録　分析と統括", rehearsal.render(data))
        self.assertNotIn("2024-W34", agreed["weeks"])
        self.assertEqual(agreed["weeks"]["2024-W39"]["periods"], 2)
        self.assertEqual(agreed["weeks"]["2024-W35"]["avoided_loss"], 717.32967)
        self.assertEqual(agreed["weeks"]["2024-W42"]["open_delta"], -729.2837)
        self.assertEqual(agreed["comparison"]["total"], -11.95403)
        self.assertEqual(agreed["net_yen"], -200)
        self.assertFalse(agreed["comparison"]["comparable"])
        self.assertIsNone(agreed["without_best"])
        self.assertIn("分析と統括の両方が候補", rehearsal.render(data))
        trial = data["weekly"]["no_replacement"]
        self.assertEqual([r["period"] for r in trial["periods"]], [2, 3])
        self.assertEqual(trial["delta"], 0)
        self.assertEqual(trial["net_yen"], -188.04597)
        self.assertNotIn("2024-W34", trial["marked_weeks"])
        self.assertFalse(trial["comparable"])
        self.assertIn("約定の比較ができない期", rehearsal.render(data))
        selected = data["weekly"]["selected_vs_value"]
        self.assertNotIn("2024-W34", selected["weeks"])
        self.assertEqual(selected["weeks"]["2024-W35"]["periods"], 1)
        self.assertEqual(selected["weeks"]["2024-W39"]["periods"], 2)
        self.assertEqual(selected["without_best"], -54.32799)
        self.assertEqual(selected["replay"]["reversed"], ["2024-W36"])
        self.assertIn("符号反転 2024-W36　再生後 -54.33円", rehearsal.render(data))
        self.assertEqual(fixed["worst_period_drawdown_pct"], 0.483)
        stress = fixed["ai_sensitivity"]["rule"]
        self.assertEqual(stress["rates"]["10"], fixed["ai"]["rule"])
        self.assertEqual(stress["rates"]["5"]["total"], -200)
        self.assertIsNone(stress["break_even_extra_ai_per_period"])
        self.assertIn("評価期の事前選択を維持した売買費用別の差", rehearsal.render(data))
        self.assertEqual(fixed["ai"]["rule"]["total"], -200)
        self.assertFalse(fixed["ai"]["rule"]["comparable"])
        weekly = data["weekly"]["selected_ai"]["single"]
        self.assertEqual(weekly["weeks"]["2024-W35"]["periods"], 1)
        self.assertAlmostEqual(weekly["at_entry"], -917.23, places=2)
        self.assertIsNone(weekly["entry_reversal"])
        self.assertIn("買い費用・AI費維持", rehearsal.render(data))
        free = weekly["by_context"]["free"]
        self.assertEqual(free["added_loss"], -717.32967)
        self.assertEqual(free["open_delta"], 729.2837)
        self.assertEqual(free["net"], 11.95403)
        self.assertEqual(weekly["by_review"], {"different": free})
        self.assertEqual(weekly["weeks"]["2024-W35"]["by_review"]["different"]["added_loss"], -717.32967)
        self.assertIn("片側だけ候補", rehearsal.render(data))
        self.assertIn("相手側の状況", rehearsal.render(data))
        self.assertEqual(weekly["weeks"]["2024-W39"]["periods"], 2)
        self.assertEqual(fixed["ai"]["single"]["ai_difference"], 140)
        self.assertEqual(fixed["ai"]["single"]["total"], -128.04597)
        launch.assert_not_called()
        connect.assert_not_called()

    def test_extension_does_not_rewrite_the_first_two_periods(self):
        fixture = rehearsal.TwoPeriods()
        original = {code: list(bars) for code, bars in fixture.market.items()}
        fixture.extend()
        self.assertEqual({code: bars[:-20] for code, bars in fixture.market.items()}, original)

    def test_future_requires_both_locks_and_preserves_the_choice_period(self):
        with self.assertRaises(ValueError):
            rehearsal.initial_market(-1)
        market = rehearsal.initial_market(0)
        original = {code: list(bars) for code, bars in market.market.items()}
        days = list(market.dates)[149:]
        self.assertEqual(len(days), 21)
        days.extend(rehearsal.business_dates(days[-1], 41)[1:])
        lock = dict(status="locked", first=days[21], last=days[40])
        for broken in (dict(lock, status="waiting"), dict(lock, first=days[20]), dict(lock, last=days[41])):
            for pair in ((lock, broken), (broken, lock)):
                with self.assertRaises(ValueError):
                    rehearsal.add_period(market, days, 20, 0, *pair)
        self.assertEqual(market.market, original)
        rehearsal.add_period(market, days, 20, 0, lock, lock)
        self.assertEqual({c: bars[:-20] for c, bars in market.market.items()}, original)
        with self.assertRaises(ValueError):
            rehearsal.add_period(market, days, 20, 0, lock, lock)
        repeat = rehearsal.initial_market(0)
        rehearsal.add_period(repeat, days, 20, 0, lock, lock)
        self.assertEqual(market.market, repeat.market)
        third = dict(status="locked", first=days[41], last=days[60])
        rehearsal.add_period(market, days, 40, 1, third, third)
        rehearsal.add_period(repeat, days, 40, 3, third, third)
        for code, bars in market.market.items():
            self.assertEqual(bars[:-20], repeat.market[code][:-20])
            self.assertNotEqual(bars[-20:], repeat.market[code][-20:])

    @patch("socket.socket.connect", side_effect=AssertionError)
    @patch("subprocess.run", side_effect=AssertionError)
    def test_generated_evaluation_periods_follow_each_registration(self, launch, connect):
        result = rehearsal.run(future_seed=20261230)
        self.assertEqual(result["future_seeds"], [40522460, 40522461])
        first, last = result["evaluation_details"]
        self.assertEqual(first["fills"], dict(lead=0, single=0, rule=0))
        self.assertEqual((first["before_ai"], first["net"]), (0, -100))
        self.assertEqual(first["ai"]["rule"]["reason"], "both_empty")
        self.assertEqual(last["ai"]["rule"]["reason"], "identical_fills")
        self.assertTrue(last["ai"]["rule"]["loss_only_from_ai"])
        self.assertFalse(last["ai"]["single"]["loss_only_from_ai"])
        self.assertEqual([row["policy"] for row in result["precommitted"]["tests"]], ["switch", "value"])
        self.assertEqual(result["weekly"]["agreement"]["stage"], "precommitted")
        self.assertEqual(result["weekly"]["agreement"]["net_yen"], -200)
        self.assertFalse(result["weekly"]["agreement"]["comparison"]["comparable"])
        self.assertAlmostEqual(result["precommitted"]["net_yen"], -1597.09, places=2)
        launch.assert_not_called()
        connect.assert_not_called()

    def test_split_fixture_accepts_disagreement_and_respects_major_objection(self):
        import paper_trio

        def case(**signals):
            return dict(signs=signals, missing={}, gate="passed")

        rows = paper_trio.classify({
            "S01": case(T1=1, T2=-1),
            "S02": case(T1=1, T2=1, T3=-1),
            "S03": case(T1=1, T2=1),
            "S04": case(T1=-1, T2=-1),
        }, lambda job: rehearsal.split_response("fixture", job)["text"])
        self.assertEqual(rows["S02"]["反証"]["評価"], "重大")
        decisions = [(row["分析"]["評価"], row["統括"]["評価"]) for row in rows.values()]
        self.assertEqual(decisions, [("保留", "候補"), ("候補", "保留"), ("候補", "候補"), ("保留", "保留")])
        with self.assertRaises(ValueError):
            rehearsal.run(split_roles=True, register=True)
        with self.assertRaises(ValueError):
            rehearsal.split_response("fixture", dict(name="lead", schema={"properties": {"S01": {"enum": []}}}))

    @patch("socket.socket.connect", side_effect=AssertionError)
    @patch("subprocess.run", side_effect=AssertionError)
    def test_both_occupied_prevents_complete_policy_comparison(self, launch, connect):
        data = rehearsal.run(split_roles=True)
        self.assertEqual(list(data["answer_context"]),
                         ["2024-08-22", "2024-08-27", "2024-08-29", "2024-09-23"])
        self.assertEqual([p["missing_answers"] for p in data["periods"]], [2, 2])
        self.assertTrue(all(r == dict(reason="both_occupied", calls=0)
                            for r in data["answer_context"].values()))
        self.assertIsNone(data["walk_forward"])
        self.assertNotIn("precommitted", data)
        self.assertFalse(data["ai"]["value"]["single"]["comparable"])
        self.assertFalse(data["ai"]["switch"]["rule"]["comparable"])
        launch.assert_not_called()
        connect.assert_not_called()
