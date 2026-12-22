"""採点後の6口座で寄り付き決済の下振れと当初の損失枠超過を判断週ごとに検算する。"""
import argparse
from collections import Counter
from datetime import date, datetime
import json
from pathlib import Path

import paper_book as book
from paper_policy_attribution import outcomes
import paper_policy_replay as replay
import paper_policy_disclosures as notices
from paper_policy_stress import material
from paper_weekly import same
from session_accounts import verify_sale
from session_stop_review import closing_gap
from swing.forward import JST, digest
from team_session import Pending


def week(day):
    year, number, _ = date.fromisoformat(day).isocalendar()
    return f"{year}-W{number:02d}"


def summarize(items):
    states = Counter(item["status"] for item in items)
    closed = [item for item in items if item["status"] == "closed"]
    gaps = [item for item in closed if "shortfall_yen" in item]
    net = round(sum(item["net"] or 0 for item in items), 5)
    shortfall = round(sum(item["shortfall_yen"] for item in gaps), 5)
    at_stop = round(sum(item.get("at_stop_yen", item["net"]) or 0 for item in items), 5)
    same(at_stop - shortfall, net)
    return dict(net=net, at_stop_net=at_stop, shortfall_yen=shortfall, gaps=len(gaps),
                losses=sum(r["net"] < 0 for r in closed),
                over_budget=sum(r["over_budget"] for r in closed),
                excess_yen=round(sum(r["excess_yen"] for r in closed), 5),
                **{s: states[s] for s in ("pending", "closed", "open", "unfilled", "gap_cancelled")})


def account_risk(wallet, samples):
    entries = outcomes(wallet)
    cash = {r["day"]: r["cash"] for r in wallet["days"]}
    days = list(samples)
    weeks = {week(d): [] for d in days}
    orders = []
    for order in wallet["orders"]:
        day, code = order["signal"], order["code"]
        firms = samples[day][3]
        label, = [k for k, f in firms.items() if f["code"] == code]
        gate = firms[label]["screen"]
        budget = cash[day] * book.RULES["risk_pct"] / 100
        row = dict(entries[day, code], signal=day, label=label, fill=order.get("fill"),
                   sold=order.get("sold"), risk_budget_yen=round(budget, 5),
                   over_budget=None, excess_yen=None)
        if row["status"] == "closed":
            dates = days[days.index(day):days.index(order["sold"])+1]
            bars = [samples[d][2][code][-1] for d in dates]
            if [b.date for b in bars] != dates:
                raise ValueError("売却までの日足が不足しています")
            verify_sale(gate, bars, order)
            row.update(over_budget=row["net"] < -budget,
                       excess_yen=round(max(0, -row["net"]-budget), 5))
            if order["state"] == "寄り付きで模擬売り":
                row.update(closing_gap(order, bars, gate["width"]))
        weeks[week(day)].append(row)
        orders.append(row)
    total = summarize(orders)
    groups = {k: summarize(v) for k, v in weeks.items()}
    same(total["net"], wallet["net"])
    same(sum(w["net"] for w in groups.values()), wallet["net"])
    return dict(total=total, weeks=groups, orders=orders)


def analyze(report, samples):
    check = replay.compare(samples)
    if any(digest(check[k]) != digest(report[k]) for k in ("accounts", "days", "expired", "missing_answers")):
        raise ValueError("採点済みの6口座を再現できません")
    by_day = {s[0]: s for s in samples}
    accounts = {p: {arm: account_risk(wallet, by_day) for arm, wallet in group.items()}
                for p, group in report["accounts"].items()}
    def gap(policy, other, arm):
        a = accounts[policy]["lead"]["total"]
        b = accounts[other][arm]["total"]
        net = round(a["net"] - b["net"], 5)
        at_stop = round(a["at_stop_net"] - b["at_stop_net"], 5)
        drag = round(a["shortfall_yen"] - b["shortfall_yen"], 5)
        same(at_stop - drag, net)
        return dict(net_delta=net, at_stop_delta=at_stop, shortfall_delta=drag)

    return dict(stage="post_score" if "lock_sha" in report else "synthetic", source=digest(report),
                model_calls=0, expired=report["expired"], missing_answers=report["missing_answers"],
                accounts=accounts, primary=gap("switch", "value", "lead"),
                secondary={p: {arm: gap(p, p, arm) for arm in ("single", "rule")} for p in accounts})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path)
    parser.add_argument("--start")
    parser.add_argument("--sha")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--disclosures", action="store_true", help="保有日の引け後の決算短信を照合")
    args = parser.parse_args(argv)
    try:
        report, samples = material(args, datetime.now(JST))
        result = analyze(report, samples)
        if args.disclosures:
            result["disclosures"] = notices.inspect(args.root, result, samples)
        print(json.dumps(result, allow_nan=False, indent=2))
    except (OSError, KeyError, IndexError, TypeError, ValueError, OverflowError, Pending) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
