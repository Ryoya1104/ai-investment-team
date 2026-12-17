"""日次の分析単独と3役の採否、保有枠・余力、元の仮注文ごとの費用込み損益を照合する。"""
import argparse
import json
from pathlib import Path

import paper_book as book
import paper_weekly as weekly
from team_forward import stamp

ARMS = ("single", "lead")


def choose(firms, accepted, account):
    if account["active"]:
        return None
    for label in accepted:
        screen = firms[label]["screen"]
        if not book.funding_issue(account, screen["limit"], screen["stop"]):
            return label
    return None


def outcome(rows, i, arm, label):
    current = weekly.state(rows[i], arm)
    order = current["order"]
    active = current["account"]["active"]
    info = dict(label=label, reason=current["reason"], held_from=active["dates"][0] if active else None)
    if not order:
        return dict(info, status="none", net=0)
    day = rows[i]["date"]
    if i+1 == len(rows):
        return dict(info, status="pending", net=None)
    # 注文の翌日から決済または評価末まで。決済当日の新規注文とは区別する。
    for j in range(i+1, len(rows)):
        next_day = rows[j]["date"]
        account = weekly.state(rows[j], arm)["account"]
        value = round(account["equity"] - order["capital"], 5)
        if "buy" not in account:
            if j != i+1:
                raise ValueError("保有の経過が途切れました")
            weekly.same(value, 0)
            status = "unfilled" if account["event"] == "指値未約定・失効" else "gap_cancelled"
            return dict(info, status=status, net=0, through=next_day)
        if account["code"] != order["code"] or account["entered"] != rows[i+1]["date"]:
            raise ValueError("仮注文と約定が一致しません")
        if not account["active"]:
            weekly.same(value, account["pnl"])
            return dict(info, status="closed", net=value, through=next_day)
        if account["active"]["dates"][0] != day:
            raise ValueError("保有の起点が異なります")
    return dict(info, status="open", net=value, through=next_day)


def decision(rows, i):
    row = rows[i]
    firms = row["firms"]
    if len({f["code"] for f in firms.values()}) != len(firms):
        raise ValueError("審査対象の重複があります")
    reviewed = bool(row["trial"])
    if reviewed and (not firms or any(f[field] not in ("候補", "保留", "見送り")
                                      for f in firms.values() for field in ("analysis", "assessment"))):
        raise ValueError("審査結果が不正です")
    choices = {arm: [k for k, f in firms.items() if reviewed and f[field] == "候補"]
               for arm, field in (("single", "analysis"), ("lead", "assessment"))}
    changed = sorted(set(choices["single"]) ^ set(choices["lead"])) if reviewed else None
    expired = stamp(row["recorded"]) >= book.moment(row["next"], 9)
    # 各方式の候補を双方の当日口座に当てる。翌日以降の余力は使わない。
    grid = {}
    for wallet in ARMS:
        state = weekly.state(row, wallet)
        account, order = state["account"], state["order"]
        grid[wallet] = {a: None if expired else choose(firms, choices[a], account) for a in ARMS}
        label = grid[wallet][wallet]
        if bool(order) != (label is not None):
            raise ValueError("候補の採否と仮注文が一致しません")
        if order:
            firm = firms[label]
            if (order["code"] != firm["code"] or order["dates"] != [row["date"]]
                    or order["capital"] != account["cash"]
                    or any(order[k] != firm["screen"][k] for k in ("limit", "stop", "width"))):
                raise ValueError("仮注文と当日の条件が異なります")
    single, lead = (outcome(rows, i, a, grid[a][a]) for a in ARMS)
    effect = "expired" if expired else "same" if reviewed else "unreviewed"
    if single["label"] != lead["label"]:
        selection = any(g["single"] != g["lead"] for g in grid.values())
        wallet = any(grid["single"][a] != grid["lead"][a] for a in ARMS)
        effect = "both" if selection and wallet else "selection" if selection else "account"
    delta = None
    if single["net"] is not None and lead["net"] is not None:
        delta = round(lead["net"] - single["net"], 5)
    return dict(date=row["date"], reviewed=reviewed, expired=expired, changed_labels=changed,
                accepted=choices if reviewed else None, by_account=grid, effect=effect,
                single=single, lead=lead, delta_yen=delta)


def report(ledger):
    totals = weekly.report(ledger)
    rows = weekly.comparable(ledger)
    days = [decision(rows, i) for i in range(len(rows))]
    weekly.same(sum(d["delta_yen"] for d in days if d["delta_yen"] is not None),
                totals["lead_minus_single"])

    def fill(item):
        return item["label"] if item["status"] in ("open", "closed") else None

    groups = {}
    for d in days:
        group = groups.setdefault(d["effect"], dict(days=0, pending=0, delta_yen=0))
        group["days"] += 1
        if d["delta_yen"] is None:
            group["pending"] += 1
        else:
            group["delta_yen"] = round(group["delta_yen"] + d["delta_yen"], 5)
    changed = sum(fill(d["single"]) != fill(d["lead"]) for d in days)
    return dict(stage=totals["stage"], start=totals["start"], date=totals["date"],
                checksum=totals["checksum"], lead_minus_single=totals["lead_minus_single"],
                selection_differences=sum(bool(d["changed_labels"]) for d in days),
                order_differences=sum(d["single"]["label"] != d["lead"]["label"] for d in days),
                fill_differences=changed, by_effect=groups,
                days=days)


def inspect(home, first):
    return report(book.history(home, first))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--start", required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(inspect(args.home, args.start), allow_nan=False, ensure_ascii=False, indent=2))
    except (OSError, KeyError, ValueError, TypeError, IndexError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
