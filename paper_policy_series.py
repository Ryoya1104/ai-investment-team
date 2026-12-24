"""連続する20日研究を両採点から再現し、決算見送りと3役の期間別の差を検査する。"""
import argparse
from copy import copy
from datetime import datetime
import json
from pathlib import Path

import paper_policy_health as health
import paper_policy_protocol as protocol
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
    remaining = [round(total - gap, 5) for gap in gaps]
    comparable = complete and all(r["status"] == "compared" for r in entries)
    return dict(deltas=gaps, statuses=[r["status"] for r in entries],
                ai_difference=round(sum(r["ai"] for r in entries), 5), total=total,
                positive=sum(v > 0 for v in gaps), negative=sum(v < 0 for v in gaps),
                tied=gaps.count(0), without_each=remaining, comparable=comparable,
                minimum_remaining=min(remaining) if comparable else None)


def comparison(group, left, right, difference):
    a, b = group["accounts"][left[0]][left[1]], group["accounts"][right[0]][right[1]]
    # 各口座の評価損益は期間AI費込み。内訳と期間差を独立に突き合わせる。
    same(a["net_yen"] - b["net_yen"], difference["net_gap_yen"])
    same(a["ai_yen"] - b["ai_yen"], difference["ai_gap_yen"])
    return dict(left=a["net_yen"] + a["ai_yen"], right=b["net_yen"] + b["ai_yen"],
                ai=difference["ai_gap_yen"], status=difference["status"])


def summarize(results, plans, checks):
    periods, calendar, switching = [], [], []
    ai = {p: {a: [] for a in ("single", "rule")} for p in ("value", "switch")}
    costs = plans[0]["costs"]
    attention = []
    for saved, plan, state in zip(results, plans, checks, strict=True):
        start = plan["days"][0]
        report = saved["report"]
        if state["status"] != "ready" or report["incomplete_coverage"]:
            attention.append(start)
        rate = report["rates"][str(costs["fee_bps"])]
        item = saved["primary"]
        same(item["new_net"] - item["old_net"], item["delta"])
        calendar.append(dict(left=item["new_net"], right=item["old_net"], ai=0, status=item["status"]))
        group = rate["filtered"]
        switching.append(comparison(group, ("switch", "lead"), ("value", "lead"), group["primary"]))
        for p, arms in ai.items():
            for a, entries in arms.items():
                entries.append(comparison(group, (p, "lead"), (p, a), group["secondary"][p][a]))
        periods.append(dict(first=start, last=saved["date"], source=digest(saved),
                            recovered=sum(r["state"] == "recovered" for r in state["runs"].values()),
                            expired=len(state["expired"]), missing_answers=len(state["missing_answers"]),
                            original_yen=item["old_net"], filtered_yen=item["new_net"],
                            original_drawdown_pct=item["old_drawdown_pct"], filtered_drawdown_pct=item["new_drawdown_pct"],
                            closed=item["trades"], unfilled=item["unfilled"], held=item["active"], pending=item["pending"]))
    return dict(stage="post_scenario_series", sessions=sum(len(p["days"]) for p in plans),
                costs=costs, model_calls=0, reset_each_period=True, periods=periods, attention=attention,
                calendar=statistics(calendar, not attention), filtered_switch=statistics(switching, not attention),
                ai={p: {a: statistics(rows, not attention) for a, rows in arms.items()} for p, arms in ai.items()})


def review(args, now):
    studies, plans = [], []
    # いずれかが途中なら、先の期間の結果も再生しない。
    for folder, sha, receipt in args.study:
        item = copy(args)
        item.out, item.sha, item.receipt = Path(folder), sha, receipt
        item.action, item.runs = "check", True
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
    if checks != [health.inspect(item, now) for item in studies]:
        raise ValueError("照合中に夜間記録が変わりました")
    return summarize(results, plans, checks)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--study", action="append", nargs=3, metavar=("OUT", "SHA", "RECEIPT"), required=True)
    args = parser.parse_args(argv)
    try:
        data = review(args, datetime.now(JST))
        print(json.dumps(data, allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError,
            AttributeError, Pending, RuntimeError) as exc:
        parser.error(str(exc))
    return int(bool(data["attention"]))


if __name__ == "__main__":
    raise SystemExit(main())
