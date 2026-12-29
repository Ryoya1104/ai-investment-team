"""採点後の3役と対照について、片方だけの仮注文が生んだ差を判断週に戻す。"""
import argparse
from datetime import date, datetime
import json
from pathlib import Path

import paper_book as book
from paper_policy_attribution import outcomes, verified
import paper_policy_replay as replay
from paper_weekly import same
from session_weekly_effects import contrast
from swing.forward import JST, digest
from team_session import Pending


def context(order, other, missing):
    day = order["signal"]
    if day in missing:
        return "missing_answers"
    if other["held"] is not None:
        return "holding"
    if other["next"] is not None:
        return "other_order"
    if book.funding_issue(other, order["limit"], order["stop"]):
        return "funding"
    return "free"


def summarize(events):
    totals = dict(added_loss=0, added_profit=0, avoided_loss=0, missed_profit=0, open_delta=0)
    counts = dict(common=0, lead_only=0, control_only=0, pending=0, unfilled=0, gap_cancelled=0)
    groups = {}
    for side, state, value, reason in events:
        counts[side] += 1
        if state in ("pending", "unfilled", "gap_cancelled"):
            counts[state] += 1
        if side == "common":
            continue
        sign = 1 if side == "lead_only" else -1
        group = groups.setdefault(reason, dict.fromkeys((*totals, "count", "net", "lead_only", "control_only",
                                                         "pending", "unfilled", "gap_cancelled"), 0))
        group[side] += 1
        if state in ("pending", "unfilled", "gap_cancelled"):
            group[state] += 1
        group["count"] += 1
        if value is None:
            continue
        delta = sign * value
        group["net"] = round(group["net"] + delta, 5)
        if state == "closed":
            if side == "lead_only":
                key = "added_loss" if value < 0 else "added_profit"
            else:
                key = "avoided_loss" if value < 0 else "missed_profit"
        elif state == "open":
            key = "open_delta"
        else:
            continue
        totals[key] += delta
        group[key] = round(group[key] + delta, 5)
    net = round(sum(totals.values()), 5)
    same(sum(g["net"] for g in groups.values()), net)
    return dict(counts, **{k:round(v, 5) for k,v in totals.items()}, net=net, by_context=groups)


def pair(lead, control, missing):
    left, right = outcomes(lead), outcomes(control)
    daily = [{r["day"]: r for r in a["days"]} for a in (lead, control)]
    orders = {(o["signal"], o["code"]): o for a in (lead, control) for o in a["orders"]}
    weeks = {k: [] for k in lead["weeks"]}
    for key, order in orders.items():
        if any(key[0] not in dates for dates in daily):
            raise ValueError("約定の判断日が期間外です")
        year, number, _ = date.fromisoformat(key[0]).isocalendar()
        if key in left and key in right:
            if left[key] != right[key]:
                raise ValueError("同じ候補の約定結果が異なります")
            event = ("common", left[key]["status"], None, None)
        else:
            chosen = key in left
            result = left[key] if chosen else right[key]
            other = daily[1 if chosen else 0][key[0]]
            event = ("lead_only" if chosen else "control_only", result["status"],
                     result["net"], context(order, other, missing))
        weeks[f"{year}-W{number:02d}"].append(event)
    totals = summarize([e for events in weeks.values() for e in events])
    weekly = {w: summarize(events) for w, events in weeks.items()}
    diff = contrast(lead, control)
    same(sum(row["net"] for row in weekly.values()), totals["net"])
    same(totals["net"], diff["delta"])
    return dict(status=diff["status"], total=totals, weeks=weekly)


def analyze(report):
    policies = {p: {a: pair(group["lead"], group[a], report["missing_answers"])
                    for a in ("single", "rule")} for p, group in report["accounts"].items()}
    return dict(stage="post_score" if "lock_sha" in report else "synthetic",
                source=digest(report), expired=report["expired"], missing_answers=report["missing_answers"],
                policies=policies, model_calls=0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path)
    parser.add_argument("--start")
    parser.add_argument("--sha")
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args(argv)
    values = args.root, args.home, args.out, args.start, args.sha
    try:
        if args.demo:
            if any(values):
                parser.error("架空例は単独指定です")
            report = replay.compare(replay.demo())
        else:
            if not all(values):
                parser.error("採点時と同じ資料・指紋が必要です")
            report, _ = verified(args, datetime.now(JST))
        print(json.dumps(analyze(report), allow_nan=False, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, IndexError, OverflowError, OSError, Pending) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
