from unittest import TestCase
from unittest.mock import patch

import paper_future_panel as panel


def week(value):
    return dict(net=value, added_loss=0, missed_profit=0, open_delta=value)


def sample(seed, net):
    def totals(delta):
        return dict(total=delta, comparable=seed != 1)

    def weeks(delta):
        return dict(gross=delta+2, fee_delta=2, weeks={"W1": week(delta), "W2": week(0)})

    tests = [dict(policy=name, net_yen=amount, source=source) for name, amount, source in
             (("switch", net, "b"), ("value", 0, "c"))]
    fixed = dict(stage="precommitted", tests=tests, net_yen=net, worst_period_drawdown_pct=1,
                 robustness=dict(value=dict(rates={"10": totals(3)})),
                 ai=dict(single=totals(-2), rule=totals(0)))
    weekly = dict(selected_vs_value=weeks(3), selected_ai=dict(single=weeks(-2), rule=weeks(0)),
                  agreement=dict(weeks(1), comparison=totals(1), net_yen=net+1, stage="precommitted"))
    return dict(evaluation_details=[], attention=[], model_calls=0, training_market="same", future_seeds=[2*seed, 2*seed+1], costs=dict(fee_bps=10),
                periods=[dict(source=k) for k in "abc"], precommitted=fixed, weekly=weekly)


class PanelTest(TestCase):
    def test_fee_only_loss_needs_identical_or_empty_fills(self):
        gap = panel.rehearsal.explain_gap
        for status, count in (("no_fills", 0), ("identical_fills", 1)):
            row = gap(status, count, count, -100, 100)
            self.assertTrue(row["loss_only_from_ai"])
            self.assertEqual(row["before_ai"], 0)
            with self.assertRaises(ValueError):
                gap(status, count, count, -99, 100)
        for a, b, reason in ((0, 1, "lead_empty"), (1, 0, "control_empty"), (1, 1, "compared")):
            row = gap("compared" if a and b else "no_fills", a, b, -70, 70)
            self.assertEqual(row["reason"], reason)
            self.assertFalse(row["loss_only_from_ai"])
        for status, a, b in (("no_fills", 1, 1), ("identical_fills", 2, 1), ("compared", 0, 1)):
            with self.assertRaises(ValueError):
                gap(status, a, b, 0, 0)

    def test_duplicate_and_missing_seeds_do_not_start_trials(self):
        with patch.object(panel.rehearsal, "run") as run:
            for seeds in ([1], [1, 1], [-1, 0], [False, 2]):
                with self.assertRaises(ValueError):
                    panel.run(seeds)
            run.assert_not_called()

    def test_paired_differences_include_held_paths_and_tied_loss_weeks(self):
        # 中央値同士の差は1。経路ごとの差の中央値は0。
        rows = [sample(i, n) for i, n in enumerate([0, 100, 101])]
        for index, row in enumerate(rows):
            row["periods"][0]["source"] = f"run-{index}"
        for row, control in zip(rows, [0, 200, 99]):
            delta = row["precommitted"]["net_yen"] - control
            row["precommitted"]["ai"]["single"].update(total=delta, ai_difference=4)
            row["weekly"]["selected_ai"]["single"] = dict(
                gross=delta+6, fee_delta=2, weeks={w: week((delta+4)/2) for w in ("W1", "W2")})
        with patch.object(panel.rehearsal, "run", side_effect=rows):
            result = panel.run([0, 1, 2])
        item = result["comparisons"]["single"]
        self.assertEqual(item["median"], 0)
        self.assertEqual(item["held_seeds"], [1])
        self.assertEqual(item["minimum"], -100)
        worst = result["scenarios"][1]["comparisons"]["single"]["worst_weeks"]
        self.assertEqual(list(worst), ["W1", "W2"])
        self.assertIn("比較保留 1/3", panel.render(result))
        self.assertIn("最小寄与 W2　-48.00円", panel.render(result))

    def test_inconsistent_periods_or_fees_never_produce_a_partial_panel(self):
        for key, value in (("training_market", "different"), ("costs", {"fee_bps": 10, "lead_yen": 90}), ("model_calls", 1),
                           ("future_seeds", [0, 1]), ("attention", ["b"])):
            other = sample(1, 1)
            other[key] = value
            with patch.object(panel.rehearsal, "run", side_effect=[sample(0, 0), other]), self.assertRaises(ValueError):
                panel.run([0, 1])
        broken = sample(1, 1)
        broken["weekly"]["selected_ai"]["single"]["fee_delta"] += 1
        with self.assertRaises(ValueError):
            panel.scenario(1, broken)

    def test_only_declining_long_average_triggers_fixture_objection(self):
        import paper_trio
        cases = {label: dict(signs=dict(T1=1, T3=-1, **extra), missing={}, gate="passed")
                 for label, extra in (("S01", {"T4": -1}), ("S02", {"T4": 0}),
                                      ("S03", {"T4": 1}), ("S04", {}))}
        for enabled in (False, True):
            rows = paper_trio.classify(cases, lambda job: panel.rehearsal.respond(
                "fixture", job, veto_t4=enabled)["text"])
            self.assertTrue(all(row["分析"]["評価"] == "保留" for row in rows.values()))
            self.assertEqual(paper_trio.pick(rows, cases, "lead"), "S02" if enabled else "S01")
            self.assertEqual(paper_trio.pick(rows, cases, "rule"), "S01")
            self.assertEqual([k for k, v in rows.items() if v["反証"]["評価"] == "重大"],
                             ["S01"] if enabled else [])
        with self.assertRaises(ValueError):
            panel.rehearsal.run(veto_t4=True)

    def test_veto_counts_keep_training_out_of_evaluation(self):
        event = dict(week="2024-W36", day="2024-09-04", label="S01",
                     rates={"10": dict(reason="earnings", rule_net=None, before=dict(reason="pending", rule_net=None))})
        rows = [dict(sample(i, i), t4_vetoes=[2, 1, i], veto_events=[event]*(1+i)) for i in [1, 2]]
        with patch.object(panel.rehearsal, "run", side_effect=rows) as run:
            data = panel.run([1, 2], veto_t4=True)
            run.assert_called_with(future_seed=2, veto_t4=True)
        self.assertEqual(data["training_vetoes"], 2)
        self.assertEqual(data["scenarios"][1]["t4_vetoes"], [1, 2])
        self.assertIn("選択期は延べ2社", panel.render(data))
        self.assertIn("10bp　決算見送り前 判定待ち → 見送り後 決算予定で除外", panel.render(data))
        for bad in ([1, 1, 1], [2, 2], [2, -1, 0], [2, 1, 1]):
            rows[1]["t4_vetoes"] = bad
            with patch.object(panel.rehearsal, "run", side_effect=rows), self.assertRaises(ValueError):
                panel.run([1, 2], veto_t4=True)

    def test_daily_veto_count_excludes_anchor_and_rejects_inconsistent_saved_answer(self):
        ledger = [dict(date=str(i)) for i in range(100, 121)]
        periods = [dict(first="101", last="120")]
        decision = {"反証": {"根拠": "T4", "評価": "重大"}, "統括": {"評価": "保留"}}
        proof = dict(rows={"S01": decision})
        with patch.object(panel.rehearsal.paper_dashboard, "discussion", return_value=proof) as review:
            self.assertEqual(panel.rehearsal.veto_counts(None, ledger, periods), [20])
            self.assertEqual(review.call_args_list[0].args[1], ledger[1])
            decision["統括"]["評価"] = "候補"
            with self.assertRaises(ValueError):
                panel.rehearsal.veto_counts(None, ledger, periods)
