"""新たな高値更新とトレンドのみの会社を同じ日にそろえ、候補日前後の価格を点検する。"""
from __future__ import annotations

import argparse
from collections import defaultdict
import math
from statistics import fmean, median

import light_day
from swing.bars import readjust
from swing.forward import digest
from swing.record_store import save_once
import team_history as history
import team_screen_draw as draw
import team_screen_history as screen
import team_screen_prices as prices

PERIODS = ("signal", "overnight", "first", "rest", "forward")
SETS = dict(any_high=("breakout", "both"), breakout=("breakout",), both=("both",))


def interval(bars, dates, code, change):
    if (len(dates) != prices.HORIZON+2 or dates != sorted(set(dates)) or len(bars) != len(dates)
            or any(not b or b.date != d or b.code != code or
                   any(not math.isfinite(x) or x <= 0 for x in (b.o, b.c, b.factor))
                   for d, b in zip(dates, bars, strict=True))):
        raise ValueError("比較する日付・価格・会社が不正です")
    x = readjust(bars)
    base, start, last = x[1].ac, x[2], x[-1].ac
    result = dict(signal=(base/x[0].ac-1)*100, overnight=(start.ao/base-1)*100,
                  first=(start.ac/start.ao-1)*100, rest=(last/start.ac-1)*100,
                  forward=(last/start.ao-1)*100)
    check = (1+result["first"]/100)*(1+result["rest"]/100)-1
    if (not math.isclose(result["forward"], change, abs_tol=1e-10) or
            not math.isclose(check*100, change, abs_tol=1e-10)):
        raise ValueError("元の5営業日比較と異なります")
    return result


def requests(calendar, selected, actual, draws):
    wanted = defaultdict(set)
    windows = {}
    for day in draws["rows"]:
        i = calendar.index(day)
        dates = windows[day] = calendar[i-1:i+prices.HORIZON+1]
        record = actual["rows"][day]
        if (len(dates) != prices.HORIZON+2 or dates[1] != day
                or record["first"] != dates[2] or record["last"] != dates[-1]):
            raise ValueError("元の抽選日に対応する日足がそろいません")
        for d in dates:
            wanted[d].update(selected["rows"][day]["new"])
    return windows, wanted


def describe(values):
    avg = fmean(values)
    n = len(values)
    skip = None
    if n > 1:
        total = math.fsum(values)
        skip = [(total-x)/(n-1) for x in (max(values), min(values))]
    return dict(mean=avg, median=median(values), below=sum(x < 0 for x in values), leave_one_out=skip)


def matched(rows, days, subset):
    series = []
    for day in days:
        if day not in rows:
            continue
        records = list(rows[day].values())
        trend = [r for r in records if r["kind"] == "trend"]
        high = [r for r in records if r["kind"] in subset]
        if trend and high:
            series.append((day, trend, high))
    if not series:
        return dict(days=0)
    summary = dict(dates=[d for d, _, _ in series], days=len(series),
                   trend=sum(len(t) for _, t, _ in series), high=sum(len(h) for _, _, h in series))
    for k in PERIODS:
        left = [fmean(r[k] for r in trend) for _, trend, _ in series]
        right = [fmean(r[k] for r in high) for _, _, high in series]
        summary[k] = dict(trend=fmean(left), high=fmean(right),
                          difference=describe([b-a for a, b in zip(left, right, strict=True)]))
    return summary


def measure(source, selected, actual, draws, quotes, windows):
    rows = {}
    for day, dates in windows.items():
        groups = prices.pools(selected["rows"][day])
        record = actual["rows"][day]
        current = rows[day] = {}
        for kind in draw.TYPES:
            for code in groups[kind]:
                price = record["candidates"][code]
                if price is None:
                    raise ValueError("抽選対象の価格に欠測があります")
                seq = [quotes[d].get(code) for d in dates]
                current[code] = dict(kind=kind, shown=code in groups["shown"],
                                     **interval(seq, dates, code, price))
        if (set(record["candidates"]) != set(current)
                or draws["rows"][day]["actual"] != fmean(r["forward"] for r in current.values() if r["shown"])):
            raise ValueError("当初の抽選に対応する会社と価格が異なります")
    summary = {}
    for name in prices.SCOPES:
        days = prices.scope_days(name, list(selected["rows"]), actual["rows"], actual["pending"])
        summary[name] = {k: matched(rows, days, types) for k, types in SETS.items()}
    data = dict(date=source["date"], source=digest(draws), rows=rows, summary=summary,
                version=1, orders=False, models=0)
    return dict(data, checksum=digest(data))


def evaluate(args, *, save=False):
    folder, spec, source, hashes = screen.inputs(args)
    selected, actual = prices.paired(folder, spec, source)
    draws = draw.collect(selected, actual)
    if draws != prices.checked(folder / "screen-draw" / (source["date"]+".json")):
        raise ValueError("当初の抽選の集計が異なります")
    windows, wanted = requests(spec["calendar"], selected, actual, draws)
    quotes = {}
    for day, codes in wanted.items():
        listing, _, bars = history.one_day(folder / "cache", day, hashes[day])
        quotes[day] = {c: light_day.checked_bar(bars[c]) for c in codes & listing.keys() & bars.keys()}
    result = measure(source, selected, actual, draws, quotes, windows)
    dest = folder / "screen-timing"
    if save:
        save_once(dest, source["date"], result, indent=2)
    if prices.checked(dest / (source["date"]+".json")) != result:
        raise ValueError("時点別の集計が変わっています")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    screen.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    result = evaluate(args, save=args.save)
    for scope, groups in result["summary"].items():
        for name, data in groups.items():
            if scope not in ("full", "first", "other") and name != "any_high":
                continue
            steps = {k: round(data[k]["difference"]["mean"], 4) for k in PERIODS} if data["days"] else {}
            print(scope, name, data["days"], "日、トレンドのみとの差", steps)
    print("候補日の前後で区間を分けた事後点検。売買や追加のモデル依頼なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
