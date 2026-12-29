"""追加研究の確定後、決算見送りと3役の寄与を仮注文の判断週に戻して照合する。"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from copy import copy
from datetime import date, datetime
import json
from multiprocessing import get_context
from pathlib import Path

import paper_book as book
import paper_policy_ai as ai
from paper_policy_attribution import outcomes
import paper_policy_calendar as calendar
import paper_policy_cost as cost
import paper_policy_protocol as protocol
import paper_policy_recovery as recovery
import paper_policy_replay as replay
import paper_policy_reversion as reversion
from paper_policy_stress import changed, material
from paper_policy_weeks import simulate
from paper_weekly import same
from session_accounts import assumptions
from session_weekly_effects import contrast
from swing.forward import JST, digest
from team_session import Pending


def summary(events):
    # 共通の集計では変更後を3役側、変更前を対照側と同じ符号で扱う。
    row = ai.summarize(events)
    row["new_only"] = row.pop("lead_only")
    row["old_only"] = row.pop("control_only")
    row.pop("by_context")
    row.pop("common")
    return row


def weekly_fees(account):
    # 決済が翌週でも費用は新規判断に帰属。未決済は買いの費用だけ。
    fees = dict.fromkeys(account["weeks"], 0)
    outstanding = dict.fromkeys(account["weeks"], 0)
    for order in account["orders"]:
        year, number, _ = date.fromisoformat(order["signal"]).isocalendar()
        if "fill" in order and "sold" not in order:
            outstanding[f"{year}-W{number:02d}"] += book.cost(order["buy"])[1]
        for event, price in (("fill", "buy"), ("sold", "sell")):
            if event in order:
                fees[f"{year}-W{number:02d}"] += book.cost(order[price])[1]
    same(sum(fees.values()), account["fees"])
    return fees, outstanding


def include_fees(weeks, left, right):
    (a, open_a), (b, open_b) = weekly_fees(left), weekly_fees(right)
    if weeks.keys() != a.keys() or a.keys() != b.keys():
        raise ValueError("売買費用と判断週が一致しません")
    for week, row in weeks.items():
        row["open_fee_delta"] = round(open_a[week] - open_b[week], 5)
        row["fee_delta"] = round(a[week] - b[week], 5)
        row["gross"] = round(row["net"] + row["fee_delta"], 5)


def effect(before, after, removed, expected):
    old, new = outcomes(before), outcomes(after)
    if any(old[k] != new[k] for k in old.keys() & new.keys()):
        raise ValueError("共通注文の約定結果が異なります")
    dropped = old.keys() & removed
    dates = {day for day, _ in dropped}
    if sorted(dates) != expected["removed_orders"] or removed & new.keys():
        raise ValueError("見送り対象の注文が一致しません")
    weeks = {k: dict(direct=[], replacement=[], later=[]) for k in before["weeks"]}
    for key in sorted(old.keys() ^ new.keys()):
        day, _ = key
        year, number, _ = date.fromisoformat(day).isocalendar()
        row = weeks[f"{year}-W{number:02d}"]
        group = "direct" if key in dropped else "replacement" if day in dates else "later"
        entry = (new if key in new else old)[key]
        side = "lead_only" if key in new else "control_only"
        row[group].append((side, entry["status"], entry["net"], group))
    for week, groups in weeks.items():
        totals = {name: summary(events) for name, events in groups.items()}
        weeks[week] = dict(totals, net=round(sum(r["net"] for r in totals.values()), 5))
    include_fees(weeks, after, before)
    delta = expected["delta"]
    same(sum(w["net"] for w in weeks.values()), delta)
    same(after["net"] - before["net"], delta)
    return dict(delta=delta, comparable=expected["comparable"], weeks=weeks)


def additional(group, missing, costs, limited, accepted):
    comparisons = {}
    for arm in ("single", "rule"):
        data = ai.pair(group["lead"], group[arm], missing, accepted=accepted, arm=arm)
        include_fees(data["weeks"], group["lead"], group[arm])
        check = costs[arm]
        trading = data["total"]["net"]
        same(trading, check["trading_gap_yen"])
        same(trading - check["ai_gap_yen"], check["net_gap_yen"])
        comparisons[arm] = dict(weeks=data["weeks"], trading_yen=trading,
                                extra_ai_yen=check["ai_gap_yen"], net_yen=check["net_gap_yen"],
                                status=data["status"], comparable=not limited and data["status"] == "compared")
    return comparisons


def no_promotion(samples, before, after, removed, expected, limited):
    # 元の順で当日注文可能な最初の1社を選び、予定に該当すればその日は終了。
    trace = before["days"]
    wallets = {p: {arm: simulate(samples, trace, p, arm, trace[0]["day"], trace[-1]["day"],
                                 veto=removed) for arm in group}
               for p, group in before["accounts"].items()}
    prices = expected["original"]["accounts"]["value"]
    costs = cost.analyze(dict(before, accounts=wallets), 0, prices["single"]["ai_yen"], prices["lead"]["ai_yen"])
    results = {}
    for policy, group in wallets.items():
        rows = {}
        for arm, wallet in group.items():
            original = before["accounts"][policy][arm]
            filtered = after["accounts"][policy][arm]
            skip = contrast(wallet, original)
            promotion = contrast(filtered, wallet)
            total = expected["effect"][policy][arm]
            same(skip["delta"] + promotion["delta"], total["delta"])
            for week, value in total["weeks"].items():
                same(skip["weeks"][week] + promotion["weeks"][week], value)
            adjusted = costs["accounts"][policy][arm]
            same(adjusted["net_yen"] - total["old_net"], skip["delta"])
            same(total["new_net"] - adjusted["net_yen"], promotion["delta"])
            rows[arm] = dict(net_yen=adjusted["net_yen"], drawdown_pct=adjusted["drawdown_pct"],
                             fee_delta=round(wallet["fees"] - filtered["fees"], 5),
                             skip_minus_original=skip, filtered_minus_skip=promotion,
                             comparable=not limited and promotion["status"] == "compared",
                             changed_orders=changed(wallet, filtered, "signal"),
                             changed_fills=changed(wallet, filtered, "fill"),
                             active=wallet["active"], pending=wallet["pending"],
                             trades=wallet["trades"], unfilled=wallet["unfilled"])
        results[policy] = dict(accounts=rows, secondary=costs["secondary"][policy])
    return results


def agreement_trial(samples, after, policy, price):
    """分析と統括の両方が候補にした会社だけを元の順で再審査する。"""
    original = after["accounts"][policy]["lead"]
    if cost.adjust(original, 0, price["ai_yen"]) != price:
        raise ValueError("一致条件を加える前の採点が異なります")
    passed = ai.reviews(samples, after["days"], policy)
    trace = []
    for sample, day in zip(samples, after["days"], strict=True):
        date_key, _, _, firms, _, _ = sample
        labels = [label for label in day[policy]
                  if {"single", "lead"} <= passed[date_key, firms[label]["code"]]]
        trace.append(dict(day, **{policy: labels}))
    trial = simulate(samples, trace, policy, "lead", trace[0]["day"], trace[-1]["day"])
    marked = cost.adjust(trial, 0, price["ai_yen"])
    gap = ai.pair(trial, original, after["missing_answers"])
    include_fees(gap["weeks"], trial, original)
    same(marked["net_yen"] - price["net_yen"], gap["total"]["net"])
    return dict(net_yen=marked["net_yen"], drawdown_pct=marked["drawdown_pct"],
                selected_yen=price["net_yen"], selected_drawdown_pct=price["drawdown_pct"],
                status=gap["status"], weeks=gap["weeks"], trades=trial["trades"],
                active=trial["active"], pending=trial["pending"], unfilled=trial["unfilled"],
                changed_orders=changed(original, trial, "signal"), changed_fills=changed(original, trial, "fill"))


def _weekly(samples, retained, removed, rate, expected, no_replacement, replay_weeks, recovered=None,
            agreement=False):
    with assumptions(fee_bps=rate):
        before = replay.compare(samples)
        after = replay.compare(retained)
        limited = bool(before["missing_answers"] or before["expired"])
        policies = {}
        for policy, group in before["accounts"].items():
            changed = after["accounts"][policy]
            by_arm = {arm: effect(wallet, changed[arm], removed, expected["effect"][policy][arm])
                      for arm, wallet in group.items()}
            result = dict(effect=by_arm)
            for name, accounts, inputs, trace in (("original", group, samples, before["days"]),
                                                   ("filtered", changed, retained, after["days"])):
                accepted = ai.reviews(inputs, trace, policy)
                result[name] = additional(accounts, before["missing_answers"],
                                          expected[name]["secondary"][policy], limited, accepted)
            if replay_weeks:
                result["replay"] = reversion.analyze(samples, policy, before, after, expected, result)
            if agreement:
                price = expected["filtered"]["accounts"][policy]["lead"]
                result["agreement"] = agreement_trial(retained, after, policy, price)
            policies[policy] = result
        switch = ai.pair(after["accounts"]["switch"]["lead"], after["accounts"]["value"]["lead"],
                         before["missing_answers"])
        include_fees(switch["weeks"], after["accounts"]["switch"]["lead"], after["accounts"]["value"]["lead"])
        check = expected["filtered"]["primary"]
        same(check["ai_gap_yen"], 0)
        same(switch["total"]["net"], check["net_gap_yen"])
        switch.update(delta=check["net_gap_yen"], comparable=not limited and switch["status"] == "compared")
        if replay_weeks:
            target = expected["filtered"]["accounts"]["value"]["lead"]
            switch["replay"] = reversion.replay_pair(samples, "switch", "lead", after, after,
                                                     expected, target, switch, control_policy="value")
        policies["switch"]["versus_value"] = switch
        if no_replacement:
            alternatives = no_promotion(samples, before, after, removed, expected, limited)
            for policy, result in alternatives.items():
                policies[policy]["no_replacement"] = result
        if recovered is not None:
            trials = recovery.analyze(retained, after, expected["filtered"]["accounts"], recovered)
            for policy, result in trials.items():
                policies[policy]["without_recovery"] = result
        return policies


def analyze(report, samples, days, expected, *, no_replacement=False, replay_weeks=False, recovered=None,
            agreement=False):
    if digest(report) != expected["source"]:
        raise ValueError("元の採点結果が異なります")
    retained, excluded, labels = calendar.selection(report, samples, days)
    if excluded != expected["excluded"]:
        raise ValueError("見送り対象が異なります")
    removed = {k for k, label in labels.items() if label in excluded.get(k[0], [])}
    # 指定可能な片道総費用は元の費用以上。等しい場合は同じ1条件だけが残る。
    rate = max(map(int, expected["rates"]))
    with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
        return pool.submit(_weekly, samples, retained, removed, rate,
                           expected["rates"][str(rate)], no_replacement, replay_weeks, recovered, agreement).result()


def review(args, now):
    check = copy(args)
    check.action = "verify"
    check.demo = False
    return details(check, now, protocol.run(check, now))


def details(args, now, saved, *, recovered=None):
    """検証直後の追加採点と同じ原本を再読する。"""
    check = copy(args)
    check.demo = False
    report, samples = material(check, now)
    days = calendar.schedule_days(check, report, samples)
    expected = saved["report"]
    policies = analyze(report, samples, days, expected, no_replacement=getattr(args, "no_replacement", False),
                       replay_weeks=getattr(args, "replay_weeks", False), recovered=recovered,
                       agreement=getattr(args, "agreement", False))
    return dict(stage="post_scenario", source=digest(saved), model_calls=0,
                fee_bps=max(map(int, expected["rates"])), incomplete_coverage=expected["incomplete_coverage"],
                policies=policies)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path, required=True)
    for key in ("start", "sha", "receipt"):
        parser.add_argument("--"+key, required=True)
    parser.add_argument("--no-replacement", action="store_true", help="次点に繰り上げない口座も再生")
    parser.add_argument("--replay-weeks", action="store_true", help="判断週ごとに対照へ戻して再生")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(review(args, datetime.now(JST)), allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, Pending, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
