"""追加研究の確定後、決算見送りと3役の寄与を仮注文の判断週に戻して照合する。"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from copy import copy
from datetime import date, datetime
import json
from multiprocessing import get_context
from pathlib import Path

import paper_policy_ai as ai
from paper_policy_attribution import outcomes
import paper_policy_calendar as calendar
import paper_policy_protocol as protocol
import paper_policy_replay as replay
from paper_policy_stress import material
from paper_weekly import same
from session_accounts import assumptions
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
    delta = expected["delta"]
    same(sum(w["net"] for w in weeks.values()), delta)
    same(after["net"] - before["net"], delta)
    return dict(delta=delta, comparable=expected["comparable"], weeks=weeks)


def additional(group, missing, costs, limited):
    comparisons = {}
    for arm in ("single", "rule"):
        data = ai.pair(group["lead"], group[arm], missing)
        check = costs[arm]
        trading = data["total"]["net"]
        same(trading, check["trading_gap_yen"])
        same(trading - check["ai_gap_yen"], check["net_gap_yen"])
        comparisons[arm] = dict(weeks=data["weeks"], trading_yen=trading,
                                extra_ai_yen=check["ai_gap_yen"], net_yen=check["net_gap_yen"],
                                status=data["status"], comparable=not limited and data["status"] == "compared")
    return comparisons


def _weekly(samples, retained, removed, rate, expected):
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
            for name, accounts in (("original", group), ("filtered", changed)):
                result[name] = additional(accounts, before["missing_answers"],
                                          expected[name]["secondary"][policy], limited)
            policies[policy] = result
        return policies


def analyze(report, samples, days, expected):
    if digest(report) != expected["source"]:
        raise ValueError("元の採点結果が異なります")
    retained, excluded, labels = calendar.selection(report, samples, days)
    if excluded != expected["excluded"]:
        raise ValueError("見送り対象が異なります")
    removed = {k for k, label in labels.items() if label in excluded.get(k[0], [])}
    # 指定可能な片道総費用は元の費用以上。等しい場合は同じ1条件だけが残る。
    rate = max(map(int, expected["rates"]))
    with ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn")) as pool:
        return pool.submit(_weekly, samples, retained, removed, rate, expected["rates"][str(rate)]).result()


def review(args, now):
    check = copy(args)
    check.action = "verify"
    check.demo = False
    saved = protocol.run(check, now)
    report, samples = material(check, now)
    days = calendar.schedule_days(check, report, samples)
    expected = saved["report"]
    policies = analyze(report, samples, days, expected)
    return dict(stage="post_scenario", source=digest(saved), model_calls=0,
                fee_bps=max(map(int, expected["rates"])), incomplete_coverage=expected["incomplete_coverage"],
                policies=policies)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path, required=True)
    for key in ("start", "sha", "receipt"):
        parser.add_argument("--"+key, required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(review(args, datetime.now(JST)), allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, Pending, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
