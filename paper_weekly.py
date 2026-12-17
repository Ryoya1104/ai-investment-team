"""確定済みの日次模擬記録から3方式の週損益と未成立を検算する。読み取り専用。"""
import argparse
from datetime import date
import json
import math
from pathlib import Path

import paper_book as book
from paper_trio import ARMS

EPS = 0.00002


def same(a, b):
    if not math.isclose(a, b, rel_tol=0, abs_tol=EPS):
        raise ValueError("現金・時価・費用と損益が一致しません")


def state(row, arm):
    return row if arm == "lead" else row["alternatives"][arm]


def comparable(ledger):
    rows = [r for r in ledger if "alternatives" in r]
    if not rows:
        raise ValueError("3方式の日次確定記録がありません")
    opening = rows[0]["account"]
    marked = book.cost(opening["close"])[0] if opening["active"] else 0
    same(opening["cash"] + marked, opening["equity"])
    if rows[0] is ledger[0] and opening != book.balance(book.RULES["capital"]):
        raise ValueError("初日の口座が仮の元手と一致しません")
    if any(state(rows[0], arm)["account"] != rows[0]["account"] for arm in ARMS):
        raise ValueError("比較開始時の残高・保有が一致しません")
    return rows


def changes(previous, current, day):
    """当日の終値または決済値までの変化を追う。買付費は新規約定日だけ。"""
    before, after = previous["account"], current["account"]
    order, held = previous["order"], before["active"]
    position = order or held
    unfilled = after["event"] == "指値未約定・失効"
    cancelled = after["event"] == "寄り付きが損切り水準以下・新規なし"
    sold = "sell" in after
    bought = "buy" in after and after["entered"] == day
    if (int(bought) + unfilled + cancelled != int(bool(order))
            or int(sold) + int(bool(after["active"])) != int(bought or bool(held))):
        raise ValueError("前日の仮指値・保有と当日の結果が一致しません")
    cash = before["cash"]
    gross = fees = value = 0
    if bool(after["active"]) and (after["active"]["code"] != after["code"]
                                 or after["active"]["dates"] != [*position["dates"], day]):
        raise ValueError("保有の継続日が一致しません")
    if bought or held:
        if after["code"] != position["code"]:
            raise ValueError("保有銘柄が異なります")
        entry, fee = book.cost(after["buy"])
        same(fee, after["buy_fee"])
        if bought:
            cash -= entry + fee
            fees += fee
            mark = entry
        else:
            if after["entered"] != before["entered"] or after["buy"] != before["buy"]:
                raise ValueError("当初の買付記録が変わりました")
            mark = book.cost(before["close"])[0]
        if sold:
            exit_value, exit_fee = book.cost(after["sell"])
            same(exit_fee, after["sell_fee"])
            same(exit_value - exit_fee - entry - fee, after["pnl"])
            cash += exit_value - exit_fee
            fees += exit_fee
            gross = exit_value - mark
        else:
            value = book.cost(after["close"])[0]
            gross = value - mark
    net = after["equity"] - before["equity"]
    same(cash, after["cash"])
    same(cash + value, after["equity"])
    same(gross - fees, net)
    return dict(gross=gross, fees=fees, net=net, fills=int(bought), exits=int(sold),
                unfilled=int(unfilled), gap_cancelled=int(cancelled))


def report(ledger):
    rows = comparable(ledger)
    initial = rows[0]["account"]["equity"]
    groups = {}
    for i, row in enumerate(rows):
        day = row["date"]
        year, number, _ = date.fromisoformat(day).isocalendar()
        key = f"{year}-W{number:02d}"
        group = groups.setdefault(key, dict(week=key, first=day, calls=0))
        group["last"] = day
        group["calls"] += row["calls"]
        for arm in ARMS:
            current = state(row, arm)
            dest = group.setdefault(arm, dict(gross=0, fees=0, net=0, fills=0, exits=0,
                                              unfilled=0, gap_cancelled=0, submitted=0))
            if i:
                step = changes(state(rows[i-1], arm), current, day)
                for name, amount in step.items():
                    dest[name] = round(dest[name] + amount, 5)
            dest["pending"] = int(bool(current["order"]))
            dest["submitted"] += dest["pending"]
            dest["holding"] = bool(current["account"]["active"])
    net = {}
    for arm in ARMS:
        net[arm] = round(state(rows[-1], arm)["account"]["equity"] - initial, 5)
        same(sum(g[arm]["net"] for g in groups.values()), net[arm])
    for g in groups.values():
        for arm in ("single", "rule"):
            g["lead_minus_" + arm] = round(g["lead"]["net"] - g[arm]["net"], 5)
    return dict(stage="paper_journal", start=rows[0]["date"], date=rows[-1]["date"],
                checksum=rows[-1]["checksum"], initial=initial, weeks=list(groups.values()), net=net,
                lead_minus_single=round(net["lead"] - net["single"], 5),
                lead_minus_rule=round(net["lead"] - net["rule"], 5))


def inspect(home, first):
    return report(book.history(home, first))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--start", required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(inspect(args.home, args.start), allow_nan=False, indent=2))
    except (OSError, KeyError, ValueError, TypeError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
