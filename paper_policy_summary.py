"""連続する研究の検算結果から、要確認の期間・判断週と費用込みの差を表示する。"""
from paper_policy_monitor import incident_lines
from paper_weekly import same
import paper_policy_transfer as transfer
import paper_policy_evaluation as evaluation


def yen(value):
    return f"{value:+,.2f}円"


def context_lines(groups):
    labels = dict(missing_answers="回答不足", holding="先行保有", other_order="別会社を注文",
                  funding="資金・損失枠", free="上記の制約なし")
    return [f'  相手側の状況　{label}　3役のみ{row["lead_only"]}件・対照のみ{row["control_only"]}件'
            f'　差 {yen(row["net"])}　追加損失 {yen(row["added_loss"])}　見送り利益 {yen(row["missed_profit"])}'
            for key, label in labels.items() if (row := groups.get(key))]


def review_lines(groups):
    labels = dict(different="片側だけ候補", both_holding="両側候補・先行保有",
                  both_other_order="両側候補・別会社を注文", both_funding="両側候補・資金等",
                  missing_answers="回答不足")
    return [f'  採否別（状況別と重複）　{label}　{row["count"]}件　差 {yen(row["net"])}'
            f'　追加損失 {yen(row["added_loss"])}　見送り利益 {yen(row["missed_profit"])}'
            for key, label in labels.items() if (row := groups.get(key))]


def failure_lines(totals, weekly):
    """差が正の週も損失や取り逃しを残す。各週の再生は互いに独立。"""
    lines = []
    worst = min(row["net"] for row in weekly["weeks"].values())
    for week, row in sorted(weekly["weeks"].items()):
        if row["net"] >= 0 and not (row.get("added_loss") or row.get("missed_profit")):
            continue
        label = "差額が最も小さい判断週" if row["net"] == worst < 0 else "損失・見送り等の判断週"
        lines.append(f'  {label} {week}　{yen(row["net"])}'
                     f'　売買費用差 {yen(row["fee_delta"])}　追加損失 {yen(row["added_loss"])}　見送り利益 {yen(row["missed_profit"])}'
                     f'　追加利益 {yen(row["added_profit"])}　回避損失 {yen(row["avoided_loss"])}'
                     f'　未決済差 {yen(row["open_delta"])}')
        if totals["comparable"] and "replay" in weekly:
            trial = weekly["replay"]["weeks"][week]
            later = "、".join(trial["later_orders"]) or "なし"
            lines.append(f'    この週の寄与を単純控除 {yen(totals["total"] - row["net"])}'
                         f'　再生後 {yen(trial["remaining"])}　後続注文変更 {later}')
    return lines


def comparison_lines(name, totals, weekly=None, *, first_period=1):
    counts = f'正{totals["positive"]}・負{totals["negative"]}・同額{totals["tied"]}期間'
    lines = [f'{name}　合計差 {yen(totals["total"])}（AI費差 {yen(totals["ai_difference"])} 控除済み）　{counts}']
    if weekly:
        lines.append(f'  売買費用控除前の差 {yen(weekly["gross"])}　売買費用差 {yen(weekly["fee_delta"])}'
                     '（正は費用増）')
        if weekly.get("open_price_delta"):
            note = "　符号反転" if weekly["entry_reversal"] else ""
            lines.append(f'  未決済の値動きの差 {yen(weekly["open_price_delta"])}'
                         f'　各期末を買値で評価した差 {yen(weekly["at_entry"])}（買い費用・AI費維持）{note}')
        lines.extend(context_lines(weekly.get("by_context", {})))
        lines.extend(review_lines(weekly.get("by_review", {})))
        lines.extend(failure_lines(totals, weekly))
    if not totals["comparable"]:
        reasons = []
        for number, status in enumerate(totals["statuses"], first_period):
            if status == "no_fills":
                reasons.append(f"第{number}期に無約定あり")
            elif status == "same_policy":
                reasons.append(f"第{number}期は同じ方式")
            elif status == "identical_fills":
                reasons.append(f"第{number}期は同一約定")
        lines.append("  比較保留　" + ("、".join(reasons) or "夜間記録・回答を確認"))
        return lines
    if totals["minimum_remaining"] is not None:
        lines.append(f'  1期間ずつ除いた最小差 {yen(totals["minimum_remaining"])}')
    if weekly:
        if weekly["without_best"] is not None:
            weeks = "、".join(weekly["best_weeks"])
            lines.append(f'  最大寄与の1週分を単純控除 {yen(weekly["without_best"])}（{weeks}）')
        replay = weekly["replay"]
        lines.append(f'  1週ずつ対照へ戻した最小差 {yen(replay["minimum_remaining"])}')
        if not replay["reversed"]:
            lines.append("  符号の反転なし")
        for week in replay["reversed"]:
            reversal = replay["weeks"][week]
            lines.append(f'  符号反転 {week}　再生後 {yen(reversal["remaining"])}'
                         f'　後続注文変更{len(reversal["later_orders"])}日')
    return lines


def sensitivity_lines(stress):
    if len(stress["calendar"]["rates"]) == 1:
        return ["片道費用が同一のため費用増の比較なし"]
    lines = ["売買費用別の通算差（期間AI費込み、事後検算）"]
    rows = [("売買代金・3役の決算見送り後−元", stress["calendar"]),
            ("見送り後の3役　相場切替−売買代金", stress["filtered_switch"])]
    for policy, name in (("value", "売買代金"), ("switch", "相場切替")):
        for arm, other in (("single", "分析単独"), ("rule", "AIなし")):
            rows.append((f"{name}・見送り後の3役−{other}", stress["ai"][policy][arm]))
    return lines + fee_lines(rows)


def ai_cost_lines(other, tests, rates, charge):
    """費用を変えても直前期の選択は維持し、差の符号と絶対損益を区別する。"""
    names = {"switch": "相場切替", "value": "売買代金"}
    held = {"identical_fills": "同一約定", "no_fills": "無約定あり"}
    lines = [f"  3役−{other}　1期のAI費差 {yen(charge)}（売買費用控除済み）"]
    for rate, totals in rates.items():
        same(totals["ai_difference"], len(tests) * charge)
        same(sum(totals["deltas"]), totals["total"])
        for number, (test, delta, status) in enumerate(
                zip(tests, totals["deltas"], totals["statuses"], strict=True), 2):
            before = round(delta + charge, 5)
            note = ""
            if status != "compared":
                note = f"　比較保留（{held[status]}）"
            elif before > 0 > delta:
                note = "　期間AI費差でマイナスに転換"
            lines.append(f'    第{number}期 {names[test["policy"]]} {rate}bp　差はAI費控除前 {yen(before)}'
                         f' → 控除後 {yen(delta)}{note}')
    return lines


def fee_lines(rows):
    lines = []
    for name, row in rows:
        amounts = " → ".join(f'{k}bp {yen(v["total"])}' for k, v in row["rates"].items())
        lines.append(f"  {name}　{amounts}")
        if row["reversed_total"] is None:
            lines.append("    比較保留（約定差・網羅性・夜間記録を確認）")
            continue
        if row["minimum_remaining"] is None:
            lines.append("    評価が1期のため1期除外は保留")
        else:
            lines.append(f'    両費用で1期間ずつ除いた最小差 {yen(row["minimum_remaining"])}')
        if row["reversed_total"]:
            lines.append("    費用増で通算差が符号反転")
        if row["reversed_periods"]:
            lines.append("    費用増で符号反転　" + "、".join(f"第{i}期" for i in row["reversed_periods"]))
        limit = row["break_even_extra_ai_per_period"]
        if limit is not None:
            lines.append(f"    1期間除外時の追加AI費の損益分岐点（最小） {limit:,.5f}円/期")
    return lines


def recovery_lines(trials):
    if trials is None:
        return ["復旧日の検算は保留（起動記録・期限・回答を確認）"]
    lines = ["決算見送り後の新規判断　通常再生−全復旧日見送り（期間AI費は維持）"]
    for policy, name in (("value", "売買代金"), ("switch", "相場切替")):
        for arm, role in (("lead", "3役"), ("single", "分析単独"), ("rule", "AIなし")):
            for i, row in enumerate(trials[policy][arm], 1):
                if not row["skipped_orders"]:
                    continue
                note = {"no_fills": "（無約定あり）", "identical_fills": "（同一約定）"}.get(row["status"], "")
                lines.append(f'  第{i}期 {name}・{role}　{"、".join(row["skipped_orders"])}'
                             f'　差 {yen(row["delta"])}　直接 {yen(row["direct"])}'
                             f'　後続 {yen(row["later"])}　後続注文変更{len(row["later_orders"])}日{note}')
    if len(lines) == 1:
        lines.append("  復旧日に該当する仮注文なし")
    return lines


def agreement_lines(trial):
    totals = trial["comparison"]
    stage = "事前登録" if trial["stage"] == "precommitted" else "事後仮説"
    lines = [f"{stage}　分析と統括の両方が候補とした会社だけに限定（期間AI費は維持）",
             f'  評価期合計 {yen(trial["selected_yen"])} → {yen(trial["net_yen"])}　差 {yen(totals["total"])}',
             f'  売買費用控除前の差 {yen(trial["gross"])}　売買費用差 {yen(trial["fee_delta"])}（正は費用増）']
    for row in trial["periods"]:
        lines.append(f'  第{row["period"]}期　最大下落率 {row["selected_drawdown_pct"]:.3f}% → '
                     f'{row["drawdown_pct"]:.3f}%　注文変更{len(row["changed_orders"])}日'
                     f'　約定変更{len(row["changed_fills"])}日　決済{row["trades"]}件　期末保有{int(row["active"])}件')
    lines.extend(failure_lines(totals, trial))
    if not totals["comparable"]:
        lines.append("  無約定または同一約定を含むため優劣は保留")
    elif trial["without_best"] is not None:
        lines.append(f'  最大寄与の1週分を単純控除 {yen(trial["without_best"])}')
    return lines


def no_replacement_lines(trial):
    lines = ["事後検算　評価期の決算見送りで次点も見送る場合（3役・指定費用）",
             f'  合計 {yen(trial["selected_yen"])} → {yen(trial["net_yen"])}　差 {yen(trial["delta"])}',
             f'  売買費用控除前の差 {yen(trial["gross_delta"])}　売買費用差 {yen(trial["fee_delta"])}（正は費用増）']
    for row in trial["periods"]:
        note = {"no_fills": "　無約定あり", "identical_fills": "　同一約定"}.get(row["status"], "")
        lines.append(f'  第{row["period"]}期　差 {yen(row["delta"])}　最大下落率 {row["selected_drawdown_pct"]:.3f}%'
                     f' → {row["drawdown_pct"]:.3f}%　注文変更{len(row["changed_orders"])}日'
                     f'　約定変更{len(row["changed_fills"])}日{note}')
    if not trial["comparable"]:
        lines.append("  約定の比較ができない期を含むため優劣は保留")
    return lines


def render(data):
    costs = data["costs"]
    periods = data["periods"]
    weekly = data["weekly"]
    lines = [f'事後検算　{len(periods)}期間・{data["sessions"]}営業日　各期の資金と保有は独立',
             f'片道{costs["fee_bps"]}bp　仮の期間AI費　分析単独 {costs["single_yen"]:,.2f}円'
             f'　3役 {costs["lead_yen"]:,.2f}円']
    if data["attention"]:
        lines.append("記録要確認の開始日　" + "、".join(data["attention"]))
    for name, counts in weekly["runs"].items():
        if name in weekly["incidents"]:
            lines.append(f'  {name}　起動なし{counts["missing"]}　対応未確認{counts["unconfirmed"]}'
                         f'　復旧{counts["recovered"]}')
            lines.extend(incident_lines(weekly["incidents"][name]))
    lines.append("売買代金方式・3役の決算見送り前 → 見送り後")
    for i, row in enumerate(periods, 1):
        lines.append(f'  第{i}期 {row["first"]} ～ {row["last"]}　{yen(row["original_yen"])} → '
                     f'{yen(row["filtered_yen"])}　最大下落率 {row["original_drawdown_pct"]:.3f}% → '
                     f'{row["filtered_drawdown_pct"]:.3f}%')
        lines.append(f'    見送り後　決済{row["closed"]}　未成立等{row["unfilled"]}　期末保有{int(row["held"])}'
                     f'　判定待ち{int(row["pending"])}　期限後確定{row["expired"]}　回答不足{row["missing_answers"]}')
    if "without_recovery" in weekly:
        lines.extend(recovery_lines(weekly["without_recovery"]))
    if "precommitted" in data:
        fixed = data["precommitted"]
        lines.extend(evaluation.lines(fixed))
        totals = fixed["robustness"]["value"]["rates"][str(data["costs"]["fee_bps"])]
        gaps = totals["deltas"]
        statuses = [status if test["policy"] == "switch" else "same_policy"
                    for status, test in zip(data["filtered_switch"]["statuses"][1:], fixed["tests"], strict=True)]
        detail = dict(totals, ai_difference=0, statuses=statuses, positive=sum(d > 0 for d in gaps),
                      negative=sum(d < 0 for d in gaps), tied=gaps.count(0))
        lines.extend(comparison_lines("評価期の事前選択−売買代金固定", detail,
                                      weekly["selected_vs_value"], first_period=2))
        for arm, other in (("single", "分析単独"), ("rule", "AIなし")):
            lines.extend(comparison_lines(f"評価期の同一方式・3役−{other}", data["precommitted"]["ai"][arm],
                                          weekly["selected_ai"][arm], first_period=2))
        lines.append("評価期の事前選択を維持した売買費用別の差（期間AI費込み、事後検算）")
        lines.extend(fee_lines([(f"3役−{name}", fixed["ai_sensitivity"][arm])
                                for arm, name in (("single", "分析単独"), ("rule", "AIなし"))]))
        for arm, name, price in (("single", "分析単独", costs["single_yen"]), ("rule", "AIなし", 0)):
            lines.extend(ai_cost_lines(name, fixed["tests"], fixed["ai_sensitivity"][arm]["rates"],
                                       costs["lead_yen"] - price))
    if "agreement" in weekly:
        lines.extend(agreement_lines(weekly["agreement"]))
    if "no_replacement" in weekly:
        lines.extend(no_replacement_lines(weekly["no_replacement"]))
    if "walk_forward" in data:
        lines.extend(transfer.lines(data["walk_forward"]))
    lines.extend(sensitivity_lines(data["sensitivity"]))
    lines.append("判断週の差額は売買費用込み。期間AI費差は通算で控除し、週を戻しても維持。")
    lines.extend(comparison_lines("決算見送り後−元", data["calendar"], weekly["calendar"]))
    lines.extend(comparison_lines("見送り後の3役　相場切替−売買代金", data["filtered_switch"], weekly["filtered_switch"]))
    for policy, name in (("value", "売買代金"), ("switch", "相場切替")):
        for arm, other in (("single", "分析単独"), ("rule", "AIなし")):
            lines.extend(comparison_lines(f"{name}・見送り後の3役−{other}",
                                          data["ai"][policy][arm], weekly["ai"][policy][arm]))
    return "\n".join(lines)
