"""模擬口座で売り条件の継続確認が必要になる取引と、その損益を点検する。"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from functools import partial
import math
from pathlib import Path
from statistics import mean, median

from dividend_replay import verified
from swing import dividends
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest
from swing.loss_study import market_gate
from weekly_review import execute, prepare, source_parser
from weekly_trials import SEED, intraday_path

WINDOWS = (30, 31)  # 買い約定日を含む営業日数。起算日の違いを両方点検する。


def inspect_trade(trade, days, index, closes, payments, window):
    r = trade.result
    start, last = index[r.fill_date], index[r.exit_date]
    if (not r.filled or r.reason not in ("open", "stop", "gap") or last < start
            or r.reason == "open" and last != len(days) - 1):
        raise ValueError("約定・決済日の不一致または未対応の決済です")
    ex = sorted(d for d in payments[trade.code] if r.fill_date < d <= r.exit_date)
    age = last - start + 1
    time_limit = days[start + window] if age > window else None
    first = min(ex + [time_limit]) if time_limit else min(ex, default=None)
    n = trade.shares
    income = n * sum(payments[trade.code][d] for d in ex)
    buy_cost = COSTS.fee_yen + n * r.fill_price * COSTS.slippage_bps / 10000
    sell_cost = 0 if r.reason == "open" else COSTS.fee_yen + n * r.exit_price * COSTS.slippage_bps / 10000
    net = n * (r.exit_price - r.fill_price) + income - buy_cost - sell_cost
    if first is None:
        return net, None
    prior = days[index[first] - 1]
    # 最初の権利落ちより後から数え始めることはない。買い費用は既に発生し、配当はすべて以後。
    earlier = n * (closes[trade.code][prior] - r.fill_price) - buy_cost
    return net, dict(code=trade.code, signal=trade.signal_date, filled=r.fill_date, last=r.exit_date,
                     reason=r.reason, sessions=age, ex_dates=ex, time_limit=time_limit, review_from=first,
                     previous=prior, shares=n, net=net, earlier=earlier, later=net - earlier, income=income)


def inspect_account(account, days, index, closes, payments, window):
    if type(window) is not int or window < 1:
        raise ValueError("有効日数は正の整数が必要です")
    original = COSTS.net_account(dividends.credit(account, payments))
    items = []
    other, fills = 0, 0
    for t in account.trades:
        if not t.result.filled:
            continue
        fills += 1
        net, review = inspect_trade(t, days, index, closes, payments, window)
        if review is None:
            other += net
        else:
            items.append(review)
    target = original.last - original.start_yen
    earlier = sum(x["earlier"] for x in items)
    later = sum(x["later"] for x in items)
    if not math.isclose(earlier + later + other, target, abs_tol=1e-6, rel_tol=1e-12):
        raise ValueError("期限別の損益が口座と一致しません")
    return dict(fills=fills, net=target, other=other, earlier=earlier, later=later, reviews=items)


def summarize(rows):
    missing = sum(not r["fills"] for r in rows)
    if missing or not rows:
        return dict(status="no_fills", missing=missing)
    events = defaultdict(list)
    for r in rows:
        for e in r["reviews"]:
            key = tuple(e[k] for k in ("code", "signal", "review_from", "last", "reason", "shares"))
            events[key].append(e)
    details = []
    for key in sorted(events):
        group = events[key]
        common = {k: v for k, v in group[0].items() if k not in ("net", "earlier", "later")}
        details.append(dict(**common, paths=len(group), mean_net=mean(x["net"] for x in group),
                            mean_later=mean(x["later"] for x in group)))
    averages = {k: mean(r[k] for r in rows) for k in ("net", "earlier", "later", "other")}
    return dict(status="complete", means=averages, median_net=median(r["net"] for r in rows),
                affected=sum(bool(r["reviews"]) for r in rows),
                exits=sum(any(e["reason"] != "open" for e in r["reviews"]) for r in rows),
                marked=sum(any(e["reason"] == "open" for e in r["reviews"]) for r in rows),
                counts=sorted({len(r["reviews"]) for r in rows}), events=details)


def simulate(data, days, records, payments, paths):
    if type(paths) is not int or paths < 1 or [r.date for r in records] != days:
        raise ValueError("経路数または営業日が不正です")
    index = {d: i for i, d in enumerate(days)}
    closes = {c: {b.date: b.c for b in bars} for c, bars in data.items()}
    available = {c: set(days) for c in data}
    samples = {str(n): [] for n in WINDOWS}
    for trial in range(paths):
        acct = checked_account(data, records, intraday_path(trial), days, available, None)
        for n in WINDOWS:
            samples[str(n)].append(inspect_account(acct, days, index, closes, payments, n))
    return dict(windows={n: summarize(rows) for n, rows in samples.items()}, samples_digest=digest(samples))


def experiment(market, start, end, *, cash, paths=PATHS):
    data, days, stamp = prepare(market, start, end)
    payments = verified(cash, days, set(data))
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    return dict(date=end, start=start, data=stamp, stage="retrospective", model_calls=0,
                paths=paths, seed=SEED, path_method="sha256-code-day-v1", costs=asdict(COSTS),
                payouts=digest(cash), **simulate(data, days, records, payments, paths))


def main(argv=None):
    parser = source_parser(__doc__)
    parser.add_argument("--dividends", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        cash = dividends.load_payments(args.dividends)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    result = execute(partial(experiment, cash=cash), parser, args)
    print("事後点検", result["start"], result["date"], "税引前配当込み。実際の注文期限は未確認。")
    for n, row in result["windows"].items():
        if row["status"] != "complete":
            print("約定のない経路があるため保留", row["missing"])
            continue
        print(f'買い約定日を含む仮の{n}営業日、要確認 {row["affected"]}/{result["paths"]}経路')
        print("要確認の売却がある経路", row["exits"], "要確認の期末保有がある経路", row["marked"])
        parts = row["means"]
        print(f'経路平均　口座 {parts["net"]:+,.2f}円、要確認取引の前日終値まで {parts["earlier"]:+,.2f}円、'
              f'以後 {parts["later"]:+,.2f}円、その他の取引 {parts["other"]:+,.2f}円')


if __name__ == "__main__":
    main()
