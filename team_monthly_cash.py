"""月初に追跡した会社の金額を仮の資金・単位で点検する。売買の可否は判定しない。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from decimal import Decimal as D, localcontext
from pathlib import Path

from swing.forward import digest
import team_monthly_check as check
import team_monthly_comparison as compare
import team_monthly_filing_trial as filing_trial
import team_monthly_score as scores
import team_monthly_trial as monthly
from team_inputs import private_folder
from team_session import fixed

CASH = 300000
SLOTS = 2
LOT = 100
HORIZON = 5
COSTS = (5, 0, 10)
ORDER = ("forward", "reverse")


def plan(folder, source, *, save=False):
    day = source["date"]
    spec = dict(date=day, version=1, source=digest(source), dates=sorted(source["packets"]),
                overlap=source["overlap"], capital=CASH, slots=SLOTS, lot=LOT, horizon=HORIZON,
                costs=list(COSTS), order=list(ORDER), primary=[COSTS[0], ORDER[0]],
                fixed_legs="signal_close_then_next_open_to_session_close", carry=True,
                include_dividends=False, include_tax=False, stop=False, ignore_schedule=True,
                evaluation_only=True, orders=False, no_selection="hold_cash")
    data = dict(spec, checksum=digest(spec))
    fixed(folder / "cash-plan", day, data, save)
    return data


def periods(source, charts, extra=None):
    days = source["calendar"]
    valid, excluded = {}, {}
    for d in sorted(source["packets"]):
        start = days.index(d)+1
        sessions = days[start:start+HORIZON]
        result = charts["horizons"][str(HORIZON)]
        if len(sessions) < HORIZON:
            excluded[d] = "not_due"
            continue
        row = result["daily"][d]
        if row["first"] != sessions[0] or row["last"] != sessions[-1]:
            raise ValueError("比較の起点・終点が一致しません")
        if row["groups"]["all"]["status"] != "measured":
            excluded[d] = row["groups"]["all"]["status"]
            continue
        if row["groups"]["lead"]["status"] not in ("measured", "no_selection"):
            excluded[d] = "chart_incomplete"
            continue
        groups = dict(all=row["groups"]["all"], chart_single=row["groups"]["single"],
                      chart_lead=row["groups"]["lead"])
        if extra is not None:
            added = extra["horizons"][str(HORIZON)]["daily"][d]
            if (added["companies"] != row["companies"] or added["first"] != row["first"]
                    or added["last"] != row["last"] or added["benchmark_pct"] != row["benchmark_pct"]):
                raise ValueError("決算追加の試験で日足または会社が変わりました")
            for k in ("filing_single", "filing_lead"):
                groups[k] = added["groups"][k]
        if any(v["status"] not in ("measured", "no_selection") for v in groups.values()):
            excluded[d] = "incomplete"
            continue
        if valid and valid[next(reversed(valid))]["sessions"][-1] >= sessions[0]:
            raise ValueError("各月の保有期間が重なっています")
        labels = {k: v["code"] for k, v in source["packets"][d]["rows"].items()}
        if set(labels) != set(row["companies"]) or len(set(labels.values())) != len(labels):
            raise ValueError("候補の対応が不正です")
        for g in groups.values():
            chosen = g["members"]
            if (len(set(chosen)) != len(chosen) or not set(chosen) <= set(labels)
                    or bool(chosen) != (g["status"] == "measured")):
                raise ValueError("追跡・見送りが対応しません")
        valid[d] = dict(sessions=sessions, codes=labels, groups={k: g["members"] for k, g in groups.items()})
    return valid, excluded


def positive(value):
    number = D(str(value))
    if not number.is_finite() or number <= 0:
        raise ValueError("価格または調整係数が不正です")
    return number


def closing(market, sessions, code, principal):
    units = principal/positive(market[sessions[0]][code]["O"])
    values, events = {}, []
    for i, d in enumerate(sessions):
        row = market[d][code]
        if i:
            factor = positive(row["AdjFactor"])
            units /= factor
            if factor != 1:
                events.append(d)
        values[d] = units * positive(row["C"])
    return values, events


def choose(row, signal, group, limit, cost, order):
    # 翌日の価格は参照しない。枠が空いても、寄り付き後の候補補充はしない。
    picked, reasons = [], {}
    for label in sorted(row["groups"][group], reverse=order == "reverse"):
        code = row["codes"][label]
        if positive(signal[code]["C"])*LOT*(1+cost) > limit:
            reasons[label] = "outside"
        elif len(picked) == SLOTS:
            reasons[label] = "slots"
        else:
            picked.append(label)
    return picked, reasons


def one_month(d, row, group, start, cost, order, market):
    sessions = row["sessions"]
    limit = start/SLOTS
    picked, skipped = choose(row, market[d], group, limit, cost, order)
    opened, closed, benchmark = D(0), D(0), D(0)
    legs, marks = {}, dict.fromkeys(sessions, D(0))
    for label in picked:
        code = row["codes"][label]
        principal = LOT*positive(market[sessions[0]][code]["O"])
        if principal*(1+cost) > limit:
            skipped[label] = "opening"
            continue
        path, events = closing(market, sessions, code, principal)
        exit_value = path[sessions[-1]]
        gross = exit_value-principal
        fee = cost*(exit_value+principal)
        legs[label] = dict(principal=str(principal), gross=str(gross), fees=str(fee), net=str(gross-fee),
                           events=events)
        opened += principal
        closed += exit_value
        for day, value in path.items():
            marks[day] += value
    if opened:
        etf, _ = closing(market, sessions, check.ETF, opened)
        benchmark = etf[sessions[-1]]*(1-cost)-opened*(1+cost)
    cash = start-opened*(1+cost)
    if cash < 0:
        raise ValueError("仮の残高を超えています")
    values = {day: cash+value for day, value in marks.items()}
    values[sessions[-1]] -= cost*closed
    pnl = values[sessions[-1]]-start
    return dict(start=str(start), limit=str(limit), selected=picked, skipped=skipped, legs=legs,
                end=str(start+pnl), net=str(pnl), invested=str(opened), fees=str((opened+closed)*cost),
                gross=str(closed-opened), etf=str(benchmark), marks={k: str(v) for k, v in values.items()})


def account(windows, group, bps, order, market):
    if order not in ORDER or bps not in COSTS:
        raise ValueError("予定していない試算です")
    if not windows:
        return dict(status="no_months", months=0)
    history = {}
    cash = peak = D(CASH)
    decline = D(0)
    for d, row in windows.items():
        month = one_month(d, row, group, cash, D(bps)/10000, order, market)
        history[d] = month
        for value in month["marks"].values():
            balance = D(value)
            peak = max(peak, balance)
            decline = max(decline, (peak-balance)*100/peak)
        cash = D(month["end"])
    active = [D(r["net"]) for r in history.values() if r["legs"]]
    positions = [D(v["net"]) for r in history.values() for v in r["legs"].values()]
    totals = {k: str(sum((D(r[k]) for r in history.values()), D(0))) for k in ("gross", "fees", "etf", "invested")}
    no_selection = sum(not r["groups"][group] for r in windows.values())
    unused = len(history)-len(active)-no_selection
    reasons = Counter(s for r in history.values() for s in r["skipped"].values())
    if abs(cash-CASH-D(totals["gross"])+D(totals["fees"])) > D("0.000001"):
        raise ValueError("仮の残高と費用が一致しません")
    return dict(status="calculated", months=len(history), no_selection=no_selection, unused=unused, reasons=dict(reasons),
                active=len(active), positions=len(positions), monthly=scores.signs(active), legs=scores.signs(positions),
                net=str(cash-CASH), end=str(cash), net_pct=str((cash-CASH)/CASH*100), drawdown_pct=str(decline),
                totals=totals, history=history)


def simulate(source, spec, chart, market, extra=None):
    windows, excluded = periods(source, chart, extra)
    names = ["all", "chart_single", "chart_lead"]
    if extra is not None:
        names += ["filing_single", "filing_lead"]
    results = {}
    with localcontext() as context:
        context.prec = 38
        for scope in ("full", "new_dates"):
            included = {d: v for d, v in windows.items() if scope == "full" or d not in source["overlap"]}
            runs = {f"{order}_{bps}": {name: account(included, name, bps, order, market) for name in names}
                    for bps in COSTS for order in ORDER}
            results[scope] = dict(dates=list(included), runs=runs)
    data = dict(date=spec["date"], plan=digest(spec), chart=digest(chart), excluded=excluded,
                extra=digest(extra) if extra is not None else None, results=results)
    return dict(data, checksum=digest(data))


def evaluate(folder, inputs, ref=None, *, save=False):
    source = inputs[0]
    spec = plan(folder, source)
    extra, after = (compare.evaluate(ref, inputs) if ref is not None else (None, None))
    chart, records = scores.evaluate(folder, inputs)
    market = check.raw_prices(folder, source)
    check.verify(source, records, market, chart)
    if extra is not None:
        check.verify(source, records, market, extra, extra=after)
    result = simulate(source, spec, chart, market, extra)
    out = folder / ("cash-with-filings" if ref is not None else "cash-chart")
    fixed(out, source["date"], result, save)
    return result


def display(data):
    print("対象外", data["excluded"])
    for key, result in data["results"].items():
        print(key, len(result["dates"]), "か月")
        for group, stats in result["runs"]["forward_5"].items():
            if stats["status"] == "no_months":
                print(group, "対象なし")
                continue
            print(group, "試算額", round(D(stats["net"])), "円、仮の配分", stats["positions"],
                  "件、月別", stats["monthly"], "見送り", stats["no_selection"], "全件枠外", stats["unused"],
                  "費用", round(D(stats["totals"]["fees"])), "円、最大下落", round(D(stats["drawdown_pct"]), 2), "%")
    print("研究用。実際の発注や損益を扱いません。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    monthly.add_options(parser)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--snapshot", type=date.fromisoformat)
    mode = parser.add_mutually_exclusive_group(required=True)
    for key in ("plan", "save", "check"):
        mode.add_argument("--"+key, action="store_true")
    args = parser.parse_args(argv)
    if bool(args.archive) != bool(args.snapshot) or (args.plan and args.archive):
        parser.error("当初は日足の条件だけを固定。決算追加の評価は履歴の保存先・取得版を併記してください")
    folder = private_folder(args.folder)
    if args.archive:
        ref, inputs = filing_trial.load(args)
    else:
        inputs = monthly.load(folder, args.from_month, args.as_of, args.prior)
        ref = None
    if args.plan:
        ref_file = folder / "cash-plan" / (inputs[0]["date"]+".json")
        if not ref_file.exists() and (folder / "scores" / ref_file.name).exists():
            parser.error("月初の価格を集計する前にだけ新しい仮条件を保存できます")
        spec = plan(folder, inputs[0], save=True)
        print("仮の金額条件を固定", len(spec["dates"]), "日分", spec["capital"], "円")
    else:
        display(evaluate(folder, inputs, ref, save=args.save))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
