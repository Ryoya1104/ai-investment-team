"""優先を固定し、翌始値と価格上限、最初の損切り位置と追従の違いを日足で調べる。"""
from __future__ import annotations

import argparse
from collections import Counter
from decimal import Decimal as D, localcontext

from swing.exits import trail_day
from swing.forward import digest
from swing.indicators import locked_limit
from swing.order_slip import round_down
from swing.paper import simulate_ifd
import team_history
import team_monthly_cash as cash
import team_priority_score as score
from team_session import fixed

ENTRY = ("opening", "limit", "through")
EXIT = ("hold", "fixed", "low_first", "high_first")
VALUE = ("trigger", "close")
MODES = [(buy, sell, mark) for buy in ENTRY for sell in EXIT for mark in VALUE
         if sell != "hold" or mark == "close"]
BASIS = "opening_hold_close"
CAP = D(team_history.BUDGET.capital)*D(str(team_history.BUDGET.risk_pct))/100
PLAN = dict(version=1, original=score.PLAN, assumptions=[list(row) for row in MODES], cap=str(CAP),
            annualized=False, no_replacement=True, retrospective=True, primary=BASIS, orders=False)


def check_series(series, gate):
    dates = [b.date for b in series]
    if (len(dates) != cash.HORIZON+1 or dates != sorted(set(dates)) or len({b.code for b in series}) != 1
            or gate["status"] != "passed" or gate["shares"] < cash.LOT or gate["width"] <= 0
            or gate["limit"] != round_down(series[0].c) or not 0 < gate["stop"] < gate["limit"]
            or (cash.positive(gate["limit"])-cash.positive(gate["stop"]))*cash.LOT > CAP):
        raise ValueError("仮条件を通過した同じ会社と期間が必要です")
    for b in series:
        for v in (b.o, b.c, b.h, b.l, b.factor):
            cash.positive(v)
        if not b.l <= min(b.c, b.o) <= max(b.o, b.c) <= b.h:
            raise ValueError("日足の始値、高安、終値を照合できません")


def sell(series, fill, initial, width, intraday, method, mark, *, carry_locked=False):
    current = initial
    for index, b in enumerate(series[1:], 1):
        if b.factor != 1:
            return dict(state="unresolved", reason="split", day=b.date)
        if locked_limit(b) and b.c < series[index-1].c:
            if index == cash.HORIZON and not carry_locked:
                return dict(state="unresolved", reason="locked", day=b.date)
            continue
        opening, low, high, close = (D(str(v)) for v in (b.o, b.l, b.h, b.c))
        reason, level = "", None
        if method != "hold":
            if index == 1 and fill <= current:
                reason, level = "entry_gap", fill
            elif index > 1 and opening <= current:
                reason, level = "gap", opening
            else:
                if method == "fixed":
                    hit = low <= current
                elif index == 1 and intraday:
                    # 始値と高値は仮の買付前の可能性がある。
                    current, hit = trail_day(current, width, fill, max(fill, close), low, close, "low_first")
                else:
                    current, hit = trail_day(current, width, opening, high, low, close, method)
                if hit:
                    reason, level = "stop", current
        # 日次口座で期限日に値幅がない場合、売れる日の判定まで持ち越す。
        if reason or (index >= cash.HORIZON and not (carry_locked and locked_limit(b))):
            price = level if reason and mark == "trigger" else close
            return dict(state="filled", reason=reason or "time", last=b.date, days=index, price=str(price),
                        reached=str(level) if level is not None else None,
                        end_stop=None if method == "hold" else str(current))
    raise ValueError("仮の評価を確定できません")


def compare_paper(series, gate, result, method):
    prior = simulate_ifd(series, 0, gate["limit"], gate["stop"], gate["width"], method)
    kind = {"entry_gap": "gap", "time": "open"}.get(result["reason"], result["reason"])
    if (not prior.filled or prior.fill_date != series[1].date or prior.exit_date != result["last"]
            or prior.reason != kind or abs(D(str(prior.fill_price))-D(result["fill"])) > D("0.000001")
            or abs(D(str(prior.exit_price))-D(result["price"])) > D("0.000001")):
        raise ValueError("既存の仮売買と追従価格が一致しません")


def trade(series, gate, budget, cost, mode):
    if mode not in MODES or not D(0) <= cost < 1 or budget < 0:
        raise ValueError("試算条件が異なります")
    check_series(series, gate)
    buy, method, mark = mode
    last, b = series[:2]
    stop, limit, width = (cash.positive(gate[k]) for k in ("stop", "limit", "width"))
    opening = cash.positive(b.o)
    if cash.positive(last.c)*cash.LOT*(1+cost) > budget:
        return dict(state="skipped", reason="outside")
    if b.factor != 1:
        return dict(state="unresolved", reason="split", day=b.date)
    if locked_limit(b) and b.c > last.c:
        return dict(state="skipped", reason="locked_up")
    intraday = buy != "opening" and opening > limit
    if intraday and cash.positive(b.l) > limit:
        return dict(state="skipped", reason="not_reached")
    if buy == "through" and intraday and cash.positive(b.l) == limit:
        return dict(state="skipped", reason="touch")
    fill = limit if intraday else opening
    principal = fill*cash.LOT
    if principal*(1+cost) > budget:
        return dict(state="skipped", reason="opening")
    result = sell(series, fill, stop, width, intraday, method, mark)
    if result["state"] != "filled":
        return result
    sold = D(result["price"])*cash.LOT
    fee = (principal+sold)*cost
    net = sold-principal-fee
    planned = (limit-stop)*cash.LOT
    entry_risk = max(D(0), (fill-stop)*cash.LOT)
    result.update(first=b.date, fill=str(fill), intraday=intraday, planned=str(planned), initial=str(stop),
                  width=str(width), entry_risk=str(entry_risk), at_stop=fill <= stop, wide=entry_risk > CAP,
                  principal=str(principal), fees=str(fee), gross=str(sold-principal), net=str(net),
                  beyond_plan=-net > planned, beyond_cap=-net > CAP)
    if buy == "limit" and method in ("low_first", "high_first") and mark == "trigger":
        compare_paper(series, gate, result, method)
    return result


def extract(base, verified, market):
    if (base["plan"] != score.PLAN or base["schedule"] != digest(verified)
            or base.get("checksum") != digest({k: v for k, v in base.items() if k != "checksum"})
            or list(base["daily"]) != sorted(verified["daily"]) or base["date"] != verified["date"]):
        raise ValueError("決算予定と優先の試算が一致しません")
    windows = {}
    for day, record in base["daily"].items():
        dates = [day, *record["sessions"]]
        if (dates[-1] > base["date"] or len(dates) != cash.HORIZON+1
                or windows and windows[next(reversed(windows))]["last"] >= dates[1]):
            raise ValueError("月初の検査日が重複しているか未確定です")
        picks, data = {}, {}
        for arm in score.PRIORITY:
            labels = record["groups"][arm]
            state = record["states"][arm]
            if (state not in {"screened", "no_options", "declined", "selected"}
                    or (state == "selected") != bool(labels) or len(labels) > 1):
                raise ValueError("元の優先が確定していません")
            picks[arm] = labels[0] if labels else None
            if labels:
                label = labels[0]
                bucket = "single" if arm == "single" else "lead"
                code = record["codes"][label]
                check = verified["daily"][day][label]
                if (label not in record["options"][bucket] or check["code"] != code
                        or any(code not in market.get(d, {}) or market[d][code].code != code
                               or market[d][code].date != d for d in dates)):
                    raise ValueError("優先と日足の会社が異なります")
                data[label] = [market[d][code] for d in dates], check["screen"]
        windows[day] = dict(last=dates[-1], picks=picks, data=data)
    return windows


def account(windows, arm, bps, mode):
    capital = D(cash.CASH)
    rate = D(bps)/10000
    history = {}
    reasons, flags = Counter(), Counter()
    profits = []
    fees, gross = D(0), D(0)
    for day, data in windows.items():
        label = data["picks"][arm]
        start = capital
        if label:
            bars, gate = data["data"][label]
            case = trade(bars, gate, capital/cash.SLOTS, rate, mode)
        else:
            case = dict(state="no_selection", reason="no_selection")
        if case["state"] == "unresolved":
            return dict(state="unresolved", stopped=day, detail=case, history=history)
        reasons[case["reason"]] += 1
        if case["state"] == "filled":
            delta = D(case["net"])
            capital += delta
            fees += D(case["fees"])
            gross += D(case["gross"])
            profits.append(delta)
            for key in ("at_stop", "wide", "beyond_plan", "beyond_cap"):
                flags[key] += case[key]
        history[day] = dict(case, label=label, start=str(start), end=str(capital))
    if capital != cash.CASH+sum(profits, D(0)) or capital-cash.CASH != gross-fees:
        raise ValueError("仮配分と残高が合いません")
    return dict(state="complete", net=str(capital-cash.CASH), gross=str(gross), fees=str(fees),
                end=str(capital), net_pct=str((capital-cash.CASH)/cash.CASH*100), active=len(profits),
                wins=cash.scores.signs(profits), counts=dict(reasons), flags=dict(flags), history=history)


def reconcile(result, old):
    if result["state"] != "complete":
        return
    if (list(result["history"]) != list(old["history"]) or D(result["net"]) != D(old["net"])
            or D(result["fees"]) != D(old["totals"]["fees"]) or result["wins"] != old["monthly"]):
        raise ValueError("元の検査と損益が異なります")
    for day, row in result["history"].items():
        prev = old["history"][day]
        labels = [row["label"]] if row["state"] == "filled" else []
        if (list(prev["legs"]) != labels or D(prev["start"]) != D(row["start"])
                or D(prev["end"]) != D(row["end"]) or D(prev["net"]) != D(row.get("net", 0))
                or D(prev["invested"]) != D(row.get("principal", 0))):
            raise ValueError("月別の仮配分を再現できません")


def simulate(base, verified, market):
    windows = extract(base, verified, market)
    runs = {}
    with localcontext() as ctx:
        ctx.prec = 38
        for bps in cash.COSTS:
            cost = f"{cash.ORDER[0]}_{bps}"
            scenarios = runs[cost] = {}
            for mode in MODES:
                name = "_".join(mode)
                groups = scenarios[name] = {}
                for arm in score.PRIORITY:
                    report = account(windows, arm, bps, mode)
                    if name == BASIS:
                        reconcile(report, base["results"]["full"]["runs"][cost][arm])
                    groups[arm] = report
    record = dict(date=base["date"], plan=PLAN, basis=digest(base), primary=base["primary"],
                  runs=runs, new_models=0, orders=False, changes_priority=False)
    return dict(record, checksum=digest(record))


def evaluate(args, *, save=False):
    base, bundle, _ = score.evaluate(args)
    return from_priority(base, bundle, save=save)


def from_priority(base, bundle, *, save=False):
    folder, _, _, verified, _, market = bundle
    report = simulate(base, verified, market)
    fixed(folder.parents[1]/"priority-exits", report["date"], report, save)
    return report, base, verified


def brief(item):
    if item["state"] == "unresolved":
        return item["stopped"]+" 未確定"
    return f'{item["active"]}件 {D(item["net"]):+,.2f}円'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    score.trial.dates.filings.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    result, _, _ = evaluate(args, save=args.save)
    for name, group in result["runs"][result["primary"]].items():
        print(name, "単独", brief(group["single"]), "統括", brief(group["lead"]))
    print("日足での感度確認。仮の損切りで売れる保証はありません。元の判断は維持、発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
