"""連続する20日研究を両採点から再現し、決算見送りと3役の期間別の差を検査する。"""
import argparse
from collections import Counter
from copy import copy
from datetime import datetime
import json
from pathlib import Path

import paper_policy_agreement as agreement
import paper_policy_evaluation as evaluation
import paper_policy_health as health
import paper_policy_impacts as impacts
import paper_policy_monitor as monitor
import paper_policy_protocol as protocol
import paper_policy_transfer as transfer
from paper_policy_reversion import combine
from paper_policy_summary import render
from paper_weekly import same
from swing.forward import JST, digest
from team_session import Pending


def validate(plans):
    if len(plans) < 2:
        raise ValueError("2期間以上が必要です")
    for prior, current in zip(plans, plans[1:]):
        # 同じ連鎖台帳を使い、前期間の最終確定日を次期間の固定基準日とする。
        if current["date"] != prior["days"][-1] or current["days"][0] <= current["date"]:
            raise ValueError("期間の重複・欠落・順序を確認してください")
        if current["costs"] != prior["costs"]:
            raise ValueError("異なる費用条件の期間を合算できません")


def statistics(entries, complete):
    gaps = [round(r["left"] - r["right"] - r["ai"], 5) for r in entries]
    total = round(sum(gaps), 5)
    remaining = [round(total - gap, 5) for gap in gaps] if len(gaps) > 1 else []
    comparable = complete and all(r["status"] == "compared" for r in entries)
    return dict(deltas=gaps, statuses=[r["status"] for r in entries],
                ai_difference=round(sum(r["ai"] for r in entries), 5), total=total,
                positive=sum(v > 0 for v in gaps), negative=sum(v < 0 for v in gaps),
                tied=gaps.count(0), without_each=remaining, comparable=comparable,
                minimum_remaining=min(remaining) if comparable and remaining else None)


def comparison(group, left, right, difference):
    a, b = group["accounts"][left[0]][left[1]], group["accounts"][right[0]][right[1]]
    # 各口座の評価損益は期間AI費込み。内訳と期間差を独立に突き合わせる。
    same(a["net_yen"] - b["net_yen"], difference["net_gap_yen"])
    same(a["ai_yen"] - b["ai_yen"], difference["ai_gap_yen"])
    return dict(left=a["net_yen"] + a["ai_yen"], right=b["net_yen"] + b["ai_yen"],
                ai=difference["ai_gap_yen"], status=difference["status"])


def selected_ai(choices, results, fee, *, specified=True):
    # 第1期は方式選択にのみ使用。評価期ごとに事前固定した同一方式の3口座を比べる。
    entries = {"single": [], "rule": []}
    for choice, saved in zip(choices, results[1:], strict=True):
        policy = choice["policy"]
        group = saved["report"]["rates"][str(fee)]["filtered"]
        if specified:
            same(group["accounts"][policy]["lead"]["net_yen"], choice["net_yen"])
        for arm, rows in entries.items():
            rows.append(comparison(group, (policy, "lead"), (policy, arm), group["secondary"][policy][arm]))
    return {arm: statistics(rows, True) for arm, rows in entries.items()}


def selected_sensitivity(choices, results, base, fee):
    # 基準費用の再生でも、指定費用の成績を見て方式を選び直さない。
    rates = {base: selected_ai(choices, results, base, specified=False),
             fee: selected_ai(choices, results, fee)}
    return {arm: sensitivity({k: v[arm] for k, v in rates.items()}, ai=True, first_period=2)
            for arm in rates[fee]}


def sensitivity(rates, *, ai, first_period=1):
    # 各期の費用差は同額。1期間を外すと、残る期数分だけAI費を負担する。
    low, high = rates[min(rates)], rates[max(rates)]
    valid = len(rates) == 2 and low["comparable"] and high["comparable"]
    threshold = None
    can_remove = valid and len(low["deltas"]) > 1
    if can_remove and ai:
        n = len(low["deltas"])
        threshold = min((r["minimum_remaining"] / (n - 1)) + r["ai_difference"] / n
                        for r in rates.values())
    return dict(rates={str(k): v for k, v in rates.items()},
                reversed_periods=[i for i, (a, b) in enumerate(zip(low["deltas"], high["deltas"], strict=True), first_period)
                                  if a * b < 0] if valid else None,
                reversed_total=low["total"] * high["total"] < 0 if valid else None,
                minimum_remaining=min(low["minimum_remaining"], high["minimum_remaining"]) if can_remove else None,
                break_even_extra_ai_per_period=round(threshold, 5) if threshold and threshold > 0 else None)


def at_rate(results, bps, complete):
    calendar, switching = [], []
    ai = {p: {a: [] for a in ("single", "rule")} for p in ("value", "switch")}
    for saved in results:
        rate = saved["report"]["rates"][str(bps)]
        item = rate["effect"]["value"]["lead"]
        same(item["new_net"] - item["old_net"], item["delta"])
        calendar.append(dict(left=item["new_net"], right=item["old_net"], ai=0, status=item["status"]))
        group = rate["filtered"]
        switching.append(comparison(group, ("switch", "lead"), ("value", "lead"), group["primary"]))
        for p, arms in ai.items():
            for a, entries in arms.items():
                entries.append(comparison(group, (p, "lead"), (p, a), group["secondary"][p][a]))
    return dict(calendar=statistics(calendar, complete), filtered_switch=statistics(switching, complete),
                ai={p: {a: statistics(rows, complete) for a, rows in arms.items()} for p, arms in ai.items()})


def summarize(results, plans, checks):
    periods, attention = [], []
    costs = plans[0]["costs"]
    fee = costs["fee_bps"]
    base = results[0]["report"]["base_bps"]
    for saved, plan, state in zip(results, plans, checks, strict=True):
        start = plan["days"][0]
        report = saved["report"]
        if state["status"] != "ready" or report["incomplete_coverage"]:
            attention.append(start)
        item = saved["primary"]
        if report["base_bps"] != base or set(report["rates"]) != {str(base), str(fee)}:
            raise ValueError("売買費用の条件が一致しません")
        check = report["rates"][str(fee)]["effect"]["value"]["lead"]
        for key in ("old_net", "new_net", "delta"):
            same(item[key], check[key])
        periods.append(dict(first=start, last=saved["date"], source=digest(saved),
                            recovered=sum(r["state"] == "recovered" for r in state["runs"].values()),
                            expired=len(state["expired"]), missing_answers=len(state["missing_answers"]),
                            original_yen=item["old_net"], filtered_yen=item["new_net"],
                            original_drawdown_pct=item["old_drawdown_pct"], filtered_drawdown_pct=item["new_drawdown_pct"],
                            closed=item["trades"], unfilled=item["unfilled"], held=item["active"], pending=item["pending"]))
    rates = {k: at_rate(results, k, not attention) for k in sorted({base, fee})}
    stress = {key: sensitivity({k: v[key] for k, v in rates.items()}, ai=False)
              for key in ("calendar", "filtered_switch")}
    stress["ai"] = {p: {a: sensitivity({k: v["ai"][p][a] for k, v in rates.items()}, ai=True)
                        for a in arms} for p, arms in rates[fee]["ai"].items()}
    return dict(stage="post_scenario_series", sessions=sum(len(p["days"]) for p in plans),
                costs=costs, model_calls=0, reset_each_period=True, periods=periods, attention=attention,
                sensitivity=stress, **rates[fee])


def weekly_contributions(periods, totals, charges):
    # 期間境界をまたぐISO週は、先に両側の判断日の寄与を合算する。
    amounts = ("added_profit", "added_loss", "avoided_loss", "missed_profit", "open_delta")
    counts = ("pending", "unfilled", "gap_cancelled")
    buckets = ("direct", "replacement", "later")
    weeks = {}
    same(sum(charges), totals["ai_difference"])
    for period, gap, charge in zip(periods, totals["deltas"], charges, strict=True):
        same(sum(row["net"] for row in period.values()) - charge, gap)
        for week, row in period.items():
            result = weeks.setdefault(week, Counter())
            result["periods"] += 1
            same(row["gross"] - row["fee_delta"], row["net"])
            result["gross"] += row["gross"]
            result["fee_delta"] += row["fee_delta"]
            result["open_fee_delta"] += row["open_fee_delta"]
            parts = [row]
            if "direct" in row:
                parts = [row[k] for k in buckets]
                for key in buckets:
                    result[key] += row[key]["net"]
            same(sum(item["net"] for item in parts), row["net"])
            for item in parts:
                same(sum(item[k] for k in amounts), item["net"])
                for field in (*amounts, *counts, "net"):
                    result[field] += item[field]
    rows = {w: {k: round(v, 5) for k, v in group.items()} for w, group in sorted(weeks.items())}
    same(sum(r["net"] for r in rows.values()) - totals["ai_difference"], totals["total"])
    gross = round(sum(r["gross"] for r in rows.values()), 5)
    fees = round(sum(r["fee_delta"] for r in rows.values()), 5)
    same(gross - fees - totals["ai_difference"], totals["total"])
    # 各期末の未決済だけを買値で評価する。支払済みの買い費用と期間AI費は維持。
    open_price_delta = round(sum(r["open_delta"] + r["open_fee_delta"] for r in rows.values()), 5)
    at_entry = round(totals["total"] - open_price_delta, 5)
    closed_gap = sum(r[k] for r in rows.values() for k in amounts if k != "open_delta")
    same(at_entry, closed_gap - sum(r["open_fee_delta"] for r in rows.values()) - totals["ai_difference"])
    best = max(row["net"] for row in rows.values())
    winners = [w for w, row in rows.items() if row["net"] == best and best > 0]
    # 固定の期間AI費は取り戻せない。判断の寄与だけを1週分引く。
    usable = winners and len(rows) > 1 and totals["comparable"]
    return dict(weeks=rows, best_weeks=winners, gross=gross, fee_delta=fees,
                open_price_delta=open_price_delta, at_entry=at_entry,
                entry_reversal=at_entry * totals["total"] < 0 if totals["comparable"] else None,
                without_best=round(totals["total"] - best, 5) if usable else None)


def merge_contexts(rows, items, field="by_context"):
    # 控除済みの売買費用は再度引かない。共通注文は理由別の件数に含めない。
    weeks = {name: {} for name in rows["weeks"]}
    totals = {}
    for item in items:
        for name, row in item["weeks"].items():
            groups = row[field]
            if sum(g["count"] for g in groups.values()) != row["lead_only"] + row["control_only"]:
                raise ValueError("片側注文の件数が一致しません")
            for reason, group in groups.items():
                weeks[name].setdefault(reason, Counter()).update(group)
                totals.setdefault(reason, Counter()).update(group)
    for name, groups in weeks.items():
        row = rows["weeks"][name]
        for key in ("added_profit", "added_loss", "missed_profit", "avoided_loss", "open_delta", "net"):
            same(sum(g[key] for g in groups.values()), row[key])
        row[field] = rounded(groups)
    rows[field] = rounded(totals)


def rounded(groups):
    return {name: {k: round(v, 5) for k, v in counts.items()} for name, counts in groups.items()}


def weekly_ai(selected, comparisons, replay):
    result = {}
    for arm, totals in comparisons.items():
        items = [p["filtered"][arm] for p in selected]
        rows = weekly_contributions([item["weeks"] for item in items], totals,
                                    [item["extra_ai_yen"] for item in items])
        merge_contexts(rows, items)
        merge_contexts(rows, items, "by_review")
        if replay:
            rows["replay"] = combine([p["replay"][arm] for p in selected], totals, rows["weeks"])
        result[arm] = rows
    return result


def selected_vs_value(switching, tests, totals, replay):
    periods, trials = [], []
    for item, test in zip(switching, tests, strict=True):
        if test["policy"] == "switch":
            periods.append(item["weeks"])
            if replay:
                trials.append(item["replay"])
        else:
            # 売買代金を選んだ期は対照そのもの。週境界だけ残し、切替方式の取引を混ぜない。
            periods.append({name: Counter() for name in item["weeks"]})
            if replay:
                trials.append(dict(total=0, weeks={
                    name: dict(attributed=0, remaining=0, effect=0,
                               changed_orders=[], later_orders=[], changed_fills=[])
                    for name in item["weeks"]}))
    rows = weekly_contributions(periods, dict(totals, ai_difference=0), [0] * len(periods))
    if replay:
        rows["replay"] = combine(trials, totals, rows["weeks"])
    return rows


def no_replacement(selected, fixed):
    """評価期の選択は固定し、決算で次点も見送る場合の差を時価評価週で検算する。"""
    periods, weeks = [], Counter()
    for number, (group, test) in enumerate(zip(selected, fixed["tests"], strict=True), 2):
        trial = group["no_replacement"]["accounts"]["lead"]
        # 単期では繰り上げあり−なし。ここでは変更案−事前選択で統一する。
        gap = trial["filtered_minus_skip"]
        delta = round(trial["net_yen"] - test["net_yen"], 5)
        same(delta, -gap["delta"])
        same(delta, -sum(gap["weeks"].values()))
        weeks.subtract(gap["weeks"])
        periods.append(dict(period=number, policy=test["policy"], selected_yen=test["net_yen"],
                            selected_drawdown_pct=test["drawdown_pct"], delta=delta, status=gap["status"],
                            **{key: trial[key] for key in ("net_yen", "fee_delta", "drawdown_pct", "changed_orders",
                                                          "changed_fills", "active", "pending")}))
    net = round(sum(row["net_yen"] for row in periods), 5)
    delta = round(net - fixed["net_yen"], 5)
    same(delta, sum(weeks.values()))
    same(delta, sum(row["delta"] for row in periods))
    fees = round(sum(row["fee_delta"] for row in periods), 5)
    return dict(periods=periods, net_yen=net, delta=delta, selected_yen=fixed["net_yen"],
                fee_delta=fees, gross_delta=round(delta + fees, 5),
                worst_period_drawdown_pct=max(row["drawdown_pct"] for row in periods),
                comparable=all(row["status"] == "compared" for row in periods),
                marked_weeks={week: round(value, 5) for week, value in sorted(weeks.items())})


def agreement_report(selected, fixed):
    periods, weeks, entries = [], [], []
    for number, (group, choice) in enumerate(zip(selected, fixed["tests"], strict=True), 2):
        row = group["agreement"]
        same(row["selected_yen"], choice["net_yen"])
        same(row["selected_drawdown_pct"], choice["drawdown_pct"])
        periods.append(dict(period=number, policy=choice["policy"],
                            **{k: v for k, v in row.items() if k != "weeks"}))
        weeks.append(row["weeks"])
        entries.append(dict(left=row["net_yen"], right=row["selected_yen"], ai=0, status=row["status"]))
    totals = statistics(entries, True)
    net = round(sum(row["net_yen"] for row in periods), 5)
    same(net - fixed["net_yen"], totals["total"])
    return dict(periods=periods, selected_yen=fixed["net_yen"], net_yen=net, comparison=totals,
                **weekly_contributions(weeks, totals, [0] * len(weeks)))


def weekly_report(data, studies, results, checks, now):
    groups = []
    skip = getattr(studies[0], "without_recovery", False)
    for item, result, state in zip(studies, results, checks, strict=True):
        recovered = None
        if skip and not data["attention"]:
            recovered = [d for d, run in state["runs"].items() if run["state"] == "recovered"]
        groups.append(impacts.details(item, now, result, recovered=recovered)["policies"])
    schedule = [p["value"]["effect"]["lead"]["weeks"] for p in groups]
    calendar = weekly_contributions(schedule, data["calendar"], [0] * len(groups))
    switching = [p["switch"]["versus_value"] for p in groups]
    switch = weekly_contributions([p["weeks"] for p in switching], data["filtered_switch"], [0] * len(groups))
    runs, incidents = {}, {}
    for state, period in zip(checks, schedule, strict=True):
        nightly = monitor.weekly(state)
        if nightly.keys() != period.keys():
            raise ValueError("夜間記録と判断週が一致しません")
        for week, counts in nightly.items():
            runs.setdefault(week, Counter()).update(counts)
        for week, events in monitor.incidents(state).items():
            incidents.setdefault(week, {}).update(events)
    ai = {policy: weekly_ai([p[policy] for p in groups], arms, studies[0].replay_weeks)
          for policy, arms in data["ai"].items()}
    if studies[0].replay_weeks:
        switch["replay"] = combine([p["replay"] for p in switching], data["filtered_switch"], switch["weeks"])
        calendar["replay"] = combine([p["value"]["replay"]["calendar"] for p in groups],
                                     data["calendar"], calendar["weeks"])
    weekly = dict(calendar=calendar, filtered_switch=switch, ai=ai, runs=runs, incidents=incidents)
    if "precommitted" in data:
        fixed = data["precommitted"]
        selected = [p[t["policy"]] for p, t in zip(groups[1:], fixed["tests"], strict=True)]
        if getattr(studies[0], "agreement", False):
            weekly["agreement"] = agreement_report(selected, fixed)
        if getattr(studies[0], "no_replacement", False):
            weekly["no_replacement"] = no_replacement(selected, fixed)
        totals = fixed["robustness"]["value"]["rates"][str(data["costs"]["fee_bps"])]
        weekly["selected_vs_value"] = selected_vs_value(switching[1:], fixed["tests"], totals,
                                                        studies[0].replay_weeks)
        weekly["selected_ai"] = weekly_ai(selected, fixed["ai"], studies[0].replay_weeks)
    if skip:
        weekly["without_recovery"] = None if data["attention"] else {
            p: {arm: [g[p]["without_recovery"][arm] for g in groups]
                for arm in ("rule", "single", "lead")} for p in ai}
    return weekly


def review(args, now):
    fingerprints = getattr(args, "agreement_seal", None)
    compare_agreement = fingerprints is not None or getattr(args, "agreement", False)
    alternative = getattr(args, "no_replacement", False) or compare_agreement
    if alternative and not getattr(args, "seal", None):
        raise ValueError("評価期の仮説検算には各評価期の事前固定が必要です")
    studies, plans = [], []
    # いずれかが途中なら、先の期間の結果も再生しない。
    for folder, sha, receipt in args.study:
        item = copy(args)
        item.out, item.sha, item.receipt = Path(folder), sha, receipt
        item.action, item.runs = "check", True
        item.agreement = compare_agreement
        item.replay_weeks = getattr(args, "replay_weeks", False)
        state = protocol.run(item, now)
        if state["status"] != "ready" or not (item.out/"scenario-score"/(state["last"]+".json")).is_file():
            raise ValueError("すべての期間で元の採点と追加採点が必要です")
        path, = (item.out/"scenario-plan").glob("*.json")
        plans.append(protocol.checked(path, receipt))
        studies.append(item)
    validate(plans)
    checks = [health.inspect(item, now) for item in studies]
    results = []
    for item in studies:
        item.action = "verify"
        results.append(protocol.run(item, now))
    data = summarize(results, plans, checks)
    seals = getattr(args, "seal", None)
    if seals is not None:
        if data["attention"]:
            raise ValueError("夜間記録・確定期限・回答がそろった期間が必要です")
        evaluation.verify_choices(studies, plans, results, seals, now)
        if fingerprints is not None:
            agreement.verify(studies, plans, seals, fingerprints, now)
        fixed = evaluation.summarize(results, data["periods"])
        base, fee = fixed["tests"][0]["fees"]
        fixed["ai_sensitivity"] = selected_sensitivity(fixed["tests"], results, base, fee)
        fixed["ai"] = {arm: row["rates"][str(fee)] for arm, row in fixed["ai_sensitivity"].items()}
        data["precommitted"] = fixed
    if getattr(args, "walk_forward", False):
        held = data["attention"] or len(results[0]["report"]["rates"]) != 2
        data["walk_forward"] = None if held else transfer.walk(results)
    if alternative or getattr(args, "weeks", False) or studies[0].replay_weeks or getattr(args, "without_recovery", False):
        data["weekly"] = weekly_report(data, studies, results, checks, now)
        if compare_agreement:
            data["weekly"]["agreement"]["stage"] = "precommitted" if fingerprints is not None else "retrospective"
    if checks != [health.inspect(item, now) for item in studies]:
        raise ValueError("照合中に夜間記録が変わりました")
    if seals is not None:
        evaluation.verify_choices(studies, plans, results, seals, now)
        if fingerprints is not None:
            agreement.verify(studies, plans, seals, fingerprints, now)
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--study", action="append", nargs=3, metavar=("OUT", "SHA", "RECEIPT"), required=True)
    parser.add_argument("--weeks", action="store_true", help="判断週の集計と最大寄与週の除外")
    parser.add_argument("--replay-weeks", action="store_true", help="境界を含む1週ずつ対照へ戻す（週別集計も表示）")
    parser.add_argument("--agreement-seal", action="append", help="一致条件を事前登録した全評価期の指紋を順に指定")
    parser.add_argument("--agreement", action="store_true", help="分析と統括がともに候補とした会社だけで事後再生（--seal 必須）")
    parser.add_argument("--no-replacement", action="store_true", help="評価期の決算見送りで次点を繰り上げない事後検算（--seal 必須）")
    parser.add_argument("--without-recovery", action="store_true", help="復旧日の新規判断を全て見送る事後検算")
    parser.add_argument("--seal", action="append", help="第2期以降の方式固定の指紋を評価期ごとに指定")
    parser.add_argument("--walk-forward", action="store_true", help="直前期の差だけで次期方式を選ぶ事後検算")
    parser.add_argument("--summary", action="store_true", help="週を戻す検算も実行し、日本語の要約を表示")
    args = parser.parse_args(argv)
    if args.summary:
        args.replay_weeks = True
    try:
        data = review(args, datetime.now(JST))
        print(render(data) if args.summary else json.dumps(data, allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError,
            AttributeError, Pending, RuntimeError) as exc:
        parser.error(str(exc))
    return int(bool(data["attention"]))


if __name__ == "__main__":
    raise SystemExit(main())
