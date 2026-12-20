"""採点後の3役口座で、切替条件から外れた候補と共通候補の約定差を検算する。"""
import argparse
from collections import Counter
from copy import copy
from datetime import date, datetime
import json
from pathlib import Path

from earnings_study import read
import paper_book as book
import paper_policy_forward as forward
import paper_policy_replay as replay
from paper_weekly import same
from swing.forward import JST, digest
from team_session import Pending


def outcomes(account):
    entries = {}
    held = 0
    for order in account["orders"]:
        key = order["signal"], order["code"]
        if key in entries:
            raise ValueError("仮注文の重複があります")
        if "sold" in order:
            status, net = "closed", order["pnl"]
        elif "fill" in order:
            status, net = "open", account["unrealized"]
            held += 1
        elif order["due"] is None:
            status, net = "pending", None
        else:
            status = "gap_cancelled" if order["state"] == "寄り付きが損切り水準以下・新規なし" else "unfilled"
            net = 0
        entries[key] = dict(status=status, net=net)
    if held != int(account["active"]) or len(entries) != account["submitted"]:
        raise ValueError("仮注文と保有数が一致しません")
    same(sum(e["net"] or 0 for e in entries.values()), account["net"])
    return entries


def describe(report, rows):
    policies = replay.POLICIES
    accounts = {p: report["accounts"][p]["lead"] for p in policies}
    orders = {p: outcomes(a) for p,a in accounts.items()}
    daily = {p: {r["day"]: r for r in a["days"]} for p,a in accounts.items()}
    events = []
    weeks = {}
    for day, source in zip(report["days"], rows, strict=True):
        d = day["day"]
        firms = source["firms"]
        if d != source["date"] or len({f["code"] for f in firms.values()}) != len(firms):
            raise ValueError("日次対象の重複または日付の相違があります")
        year, number, _ = date.fromisoformat(d).isocalendar()
        week = f"{year}-W{number:02d}"
        weeks.setdefault(week, [])
        placed = set()
        for label, firm in firms.items():
            key = d, firm["code"]
            eligible = [p for p in policies if label in day[p]]
            entry = {}
            for p in policies:
                actual = orders[p].pop(key, None)
                if actual and p not in eligible:
                    raise ValueError("条件対象外の仮注文があります")
                if d in report["expired"]:
                    reason = "expired"
                elif p not in eligible:
                    reason = "filtered"
                elif d in report["missing_answers"]:
                    reason = "unreviewed"
                elif firm["assessment"] != "候補":
                    reason = "not_selected"
                elif daily[p][d]["held"] is not None:
                    reason = "holding"
                elif p in placed:
                    reason = "lower_rank"
                elif book.funding_issue(daily[p][d], firm["screen"]["limit"], firm["screen"]["stop"]):
                    reason = "funding"
                else:
                    reason = "ordered"
                if bool(actual) != (reason == "ordered"):
                    raise ValueError("3役の採否と仮注文が一致しません")
                if actual:
                    placed.add(p)
                entry[p] = actual or dict(status=reason, net=0)
            a, b = (entry[p]["net"] for p in policies)
            gap = round(b-a, 5) if None not in (a,b) else None
            group = ("both" if len(eligible)==2 else eligible[0] if eligible else "neither")
            row = dict(day=d, label=label, regime=day["regime"], eligible=group,
                       **entry, delta_yen=gap)
            events.append(row)
            weeks[week].append(row)
    if any(orders.values()):
        raise ValueError("候補に対応しない仮注文があります")

    def summarize(items):
        by_group = {}
        for key in ("value", "switch", "both", "neither"):
            selected = [e for e in items if e["eligible"] == key]
            by_group[key] = dict(count=len(selected),
                                 delta_yen=round(sum(e["delta_yen"] or 0 for e in selected), 5))
        losses = {}
        for p in policies:
            negative = [e[p]["net"] for e in items if e[p]["status"] == "closed" and e[p]["net"] < 0]
            losses[p] = dict(count=len(negative), net_yen=round(sum(negative), 5))
        return dict(by_eligibility=by_group, closed_losses=losses,
                    pending=sum(e["delta_yen"] is None for e in items),
                    delta_yen=round(sum(g["delta_yen"] for g in by_group.values()), 5),
                    outcomes={p: dict(Counter(e[p]["status"] for e in items)) for p in policies})

    total = summarize(events)
    same(total["delta_yen"], accounts["switch"]["net"] - accounts["value"]["net"])
    return dict(stage="post_score" if "lock_sha" in report else "synthetic", source=digest(report),
                model_calls=0, expired=report["expired"], missing_answers=report["missing_answers"],
                total=total, weeks={k:summarize(v) for k,v in weeks.items()}, events=events)


def verified(args, now):
    check = copy(args)
    check.action = "check"
    state = forward.run(check, now)
    folder = args.out/"score"
    path = folder/(state["last"]+".json")
    if state["status"] != "ready" or list(folder.glob("*.json")) != [path]:
        raise ValueError("20日分の確定記録と採点済みの結果が必要です")
    saved = read(path)
    rows = [r for r in book.history(args.home, args.start) if state["first"] <= r["date"] <= state["last"]]
    if saved["lock_sha"] != args.sha.lower() or saved["journal"] != digest(rows):
        raise ValueError("固定時の指紋または採点時の記録と一致しません")
    if digest(forward.evaluate(args, rows, args.sha.lower())) != digest(saved):
        raise ValueError("採点結果を再現できません")
    return saved, rows


def review(args, now):
    return describe(*verified(args, now))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "home", "out"):
        parser.add_argument("--"+name, type=Path)
    parser.add_argument("--start")
    parser.add_argument("--sha")
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args(argv)
    try:
        values = (args.root, args.home, args.out, args.start, args.sha)
        if args.demo:
            if any(values):
                parser.error("架空例は単独指定です")
            samples = list(replay.demo())
            rows = [dict(date=d, firms={k:dict(f, assessment=a[k]["統括"]["評価"]) for k,f in firms.items()})
                    for d,_,_,firms,a,_ in samples]
            result = describe(replay.compare(samples), rows)
        else:
            if not all(values):
                parser.error("採点時と同じ資料・指紋が必要です")
            result = review(args, datetime.now(JST))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, Pending) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
