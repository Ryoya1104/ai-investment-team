"""研究用の模擬口座を週ごとに検算する。口座接続と発注は行わない。"""
from __future__ import annotations

import argparse
import math
from datetime import date
from pathlib import Path

from swing.backtest import BENCHMARK_CODE
from swing.bars import readjust
from swing.chart_units import restore
from swing.compare import FIXED, WIDTH, checked_account, portfolios
from swing.forward import COSTS, digest, fingerprints
from swing.loss_study import market_gate
from swing.record_store import save_once
from swing.rss import load_store
from swing.synthetic import make_market


def history(root):
    if any((root / "daily").glob("*.csv")):
        raise ValueError("過去チャートと日次CSVを混ぜないでください")
    data, status = load_store(root, value_scale=1000)
    if status.errors or status.refetch:
        raise ValueError("履歴の再取得が必要です")
    splits = root / "splits.csv"
    return restore(data, splits) if splits.exists() else data


def prepare(market, start, end):
    data = {c: readjust([b for b in s if b.date <= end]) for c, s in market.items()}
    hashes = fingerprints(data, end)
    if start not in hashes or list(hashes).index(start) < 80:
        raise ValueError("開始日とその前の80営業日分が必要です")
    for series in data.values():
        if any(not all(math.isfinite(v) and v > 0 for v in (b.ao, b.ah, b.al, b.ac, b.av))
               for b in series):
            raise ValueError("日足の調整値が不正です")
    days = [d for d in hashes if d >= start]
    if not days:
        raise ValueError("検証する営業日がありません")
    return data, days, digest(hashes)


def week(day):
    year, number, _ = date.fromisoformat(day).isocalendar()
    return f"{year}-W{number:02d}"


def net_change(entry, end, costs=COSTS):
    """同じ元本に対して買いと売りの値滑りを引く参考騰落率。"""
    leg = end.ac / entry.ao
    return leg - 1 - (1 + leg) * costs.slippage_bps / 10000


def account_weeks(account, data, days, costs=COSTS):
    """日別に時価変動を検算し、週単位で合算する。"""
    if [d for d, _ in account.equity] != days or costs.ai_yen:
        raise ValueError("営業日の不一致または日別に配分できない費用")
    index = {d: i for i, d in enumerate(days)}
    lookup = {c: {b.date: b for b in s} for c, s in data.items()}
    groups, daily = {}, {}
    for d in days:
        item = groups.setdefault(week(d), dict(first=d, last=d, gross=0.0, fees=0.0, net=0.0,
                                               fills=0, exits=0, by_code={}, skipped={}, unfilled=0,
                                               opportunities=[]))
        item["last"] = d
        daily[d] = item

    def missed(signal, code, reason):
        i = index[signal]
        if i + 5 >= len(days):
            return
        entry, end = days[i + 1], days[i + 5]
        ref = lookup[BENCHMARK_CODE][end].ac / lookup[BENCHMARK_CODE][entry].ao
        net = net_change(lookup[code][entry], lookup[code][end], costs)
        daily[end]["opportunities"].append(dict(code=code, signal=signal, reason=reason, end=end,
                                                stock=net, excess=net - (ref - 1)))

    for d, code, reason in account.skipped:
        skipped = daily[d]["skipped"]
        skipped[reason] = skipped.get(reason, 0) + 1
        missed(d, code, reason)
    for trade in account.trades:
        r, code = trade.result, trade.code
        if not r.filled:
            if r.reason == "not_filled":
                daily[days[index[trade.signal_date] + 1]]["unfilled"] += 1
                missed(trade.signal_date, code, "指値未成立")
            elif r.reason not in ("pending", "split"):
                raise ValueError("未約定の内訳を確認してください")
            continue
        daily[r.fill_date]["fills"] += 1
        closed = r.reason not in ("open", "split")
        if closed:
            daily[r.exit_date]["exits"] += 1
        prev = r.fill_price
        for d in days[index[r.fill_date]:index[r.exit_date] + 1]:
            item = daily[d]
            last = r.exit_price if d == r.exit_date else lookup[code][d].c
            gross = (last - prev) * trade.shares
            fees = 0.0
            if d == r.fill_date:
                fees += costs.fee_yen + r.fill_price * trade.shares * costs.slippage_bps / 10000
            if closed and d == r.exit_date:
                fees += costs.fee_yen + last * trade.shares * costs.slippage_bps / 10000
            item["gross"] += gross
            item["fees"] += fees
            item["by_code"][code] = item["by_code"].get(code, 0) + gross - fees
            prev = last

    adjusted = costs.net_account(account)
    equity = dict(adjusted.equity)
    prior = adjusted.start_yen
    for row in groups.values():
        final = equity[row["last"]]
        row["net"] = final - prior
        if not all(math.isclose(row["net"], v, abs_tol=1e-6) for v in
                   (row["gross"] - row["fees"], sum(row["by_code"].values()))):
            raise ValueError("週別損益と口座が一致しません")
        row["opportunities"].sort(key=lambda x: (x["end"], x["code"]))
        prior = final
    return dict(weeks=groups, pnl=adjusted.last - adjusted.start_yen, drawdown=adjusted.max_drawdown,
                fills=sum(t.result.filled for t in account.trades))


def review(market, start, end):
    data, days, stamp = prepare(market, start, end)
    groups = portfolios(data, days)
    variants = {"fixed": groups[FIXED], "width": groups[WIDTH],
                "market": market_gate(data[BENCHMARK_CODE], groups[WIDTH])}
    available = {c: set(days) for c in data}
    result = dict(date=end, start=start, data=stamp, bps=COSTS.slippage_bps,
                  stage="retrospective", model_calls=0, paths={})
    for order in ("low_first", "high_first"):
        result["paths"][order] = {}
        for name, records in variants.items():
            acct = checked_account(data, records, order, days, available, None)
            result["paths"][order][name] = account_weeks(acct, data, days)
    return result


def source_parser(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--demo", action="store_true")
    return parser


def command(fn, description, argv):
    parser = source_parser(description)
    return execute(fn, parser, parser.parse_args(argv))


def execute(fn, parser, args):
    try:
        if args.demo:
            if args.root or args.start or args.end:
                parser.error("デモと実データは併用できません")
            market = make_market(n_days=250)
            days = [b.date for b in market[BENCHMARK_CODE]]
            start, end = days[90], days[-1]
        else:
            if not all((args.root, args.start, args.end, args.out)):
                parser.error("--root --start --end --out が必要です")
            market, start, end = history(args.root), args.start, args.end
        result = fn(market, start, end)
        if args.out:
            print(save_once(args.out, end, result, indent=2))
        return result
    except (ValueError, TypeError, KeyError, OSError) as exc:
        parser.error(str(exc))


def main(argv=None):
    result = command(review, __doc__, argv)
    for order, variants in result["paths"].items():
        for name, data in variants.items():
            value = f"{data['pnl']:+,.0f}円" if data["fills"] else "保留"
            print(order, name, len(data["weeks"]), "週", data["fills"], "約定", value)


if __name__ == "__main__":
    main()
