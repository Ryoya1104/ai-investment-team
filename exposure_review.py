"""模擬口座のETFとの差を保有割合・時期・銘柄・約定価格・費用に分けて照合する。"""
from __future__ import annotations

from functools import partial
import math
from pathlib import Path
from statistics import mean, median

from dividend_replay import benchmark_income, verified
from swing import dividends
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest
from swing.loss_study import breakdown, market_gate
from weekly_review import execute, prepare, source_parser
from weekly_trials import SEED, intraday_path

COMPONENTS = ("allocation", "timing", "stocks", "execution", "costs")


def same_days(bars, payments, entry, end):
    """約定日の始値から最終日の終値まで。分配金も調整後の口数に統一する。"""
    income = sum(amount * bars[d].ac / bars[d].c for d, amount in payments.items() if entry < d <= end)
    return (bars[end].ac + income) / bars[entry].ao - 1


def decompose(account, lookup, positions, payments, benchmark):
    if len(positions) < 2 or account.start_yen <= 0:
        raise ValueError("投資額の比較には2営業日以上と正の元本が必要です")
    corrected = dividends.credit(account, payments)
    ledger = breakdown(corrected, COSTS, payments)
    money_days = etf = stocks = etf_cost = 0.0
    benchmark_bars = lookup[BENCHMARK_CODE]
    fills = 0
    for trade in account.trades:
        r = trade.result
        if not r.filled:
            continue
        code, first, last = trade.code, r.fill_date, r.exit_date
        if not 0 < positions[first] <= positions[last]:
            raise ValueError("約定日と保有終了日の関係が不正です")
        cash = r.fill_price * trade.shares
        money_days += cash * (positions[last] - positions[first] + 1)
        etf += cash * same_days(benchmark_bars, payments[BENCHMARK_CODE], first, last)
        etf_cost += COSTS.fee_yen + cash * COSTS.slippage_bps / 10000
        if r.reason != "open":
            sold = cash * benchmark_bars[last].ac / benchmark_bars[first].ao
            etf_cost += COSTS.fee_yen + sold * COSTS.slippage_bps / 10000
        stocks += cash * same_days(lookup[code], payments[code], first, last)
        fills += 1
    capital = account.start_yen
    weight = money_days / (capital * (len(positions) - 1))
    full = capital * benchmark
    scaled = full * weight
    gross = corrected.last - capital
    net = COSTS.net_account(corrected).last - capital
    parts = dict(allocation=scaled - full, timing=etf - scaled, stocks=stocks - etf,
                 execution=gross - stocks, costs=-ledger.expense)
    if not math.isclose(sum(parts.values()), net - full, abs_tol=1e-6):
        raise ValueError("模擬口座とETFの差の内訳が一致しません")
    return dict(fills=fills, exposure=weight, buy_hold=full, scaled=scaled, matched_etf=etf,
                matched_stocks=stocks, gross=gross, net=net, gap=net - full,
                matched_etf_cost=etf_cost, matched_etf_net=etf - etf_cost,
                matched_net_gap=net - (etf - etf_cost), **parts)


def summarize(rows):
    missing = sum(not r["fills"] for r in rows)
    if not rows or missing:
        return dict(status="no_fills", missing=missing)
    averages = {k: mean(r[k] for r in rows) for k in rows[0]}
    if not math.isclose(sum(averages[k] for k in COMPONENTS), averages["gap"], abs_tol=1e-6):
        raise ValueError("経路平均の内訳が一致しません")
    return dict(status="complete", means=averages, median_net=median(r["net"] for r in rows),
                ahead_of_matched_etf_net=sum(r["matched_net_gap"] > 1e-6 for r in rows),
                ahead_of_buy_hold=sum(r["gap"] > 1e-6 for r in rows))


def experiment(market, start, end, *, cash, paths=PATHS):
    if type(paths) is not int or paths < 1:
        raise ValueError("経路数は正の整数で指定してください")
    data, days, stamp = prepare(market, start, end)
    payments = verified(cash, days, set(data))
    bench = [b for b in data[BENCHMARK_CODE] if b.date >= start]
    benchmark, _ = benchmark_income(bench, payments, cash)
    lookup = {c: {b.date: b for b in bars} for c, bars in data.items()}
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    positions = {d: i for i, d in enumerate(days)}
    available = {c: set(days) for c in data}
    rows = []
    for trial in range(paths):
        account = checked_account(data, records, intraday_path(trial), days, available, None)
        rows.append(decompose(account, lookup, positions, payments, benchmark))
    return dict(date=end, start=start, data=stamp, stage="retrospective", model_calls=0,
                bps=COSTS.slippage_bps, payouts=digest(cash), paths=paths, seed=SEED,
                path_method="sha256-code-day-v1", benchmark=benchmark, samples_digest=digest(rows),
                **summarize(rows))


def main(argv=None):
    parser = source_parser(__doc__)
    parser.add_argument("--dividends", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        cash = dividends.load_payments(args.dividends)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    result = execute(partial(experiment, cash=cash), parser, args)
    if result["status"] == "no_fills":
        print("約定のない経路があるため保留", result["missing"])
        return
    values = result["means"]
    print("事後検証・経路平均", result["start"], result["date"], f'取得額ベースの投資割合 {values["exposure"]:.2%}')
    print(f'ETF継続保有 {values["buy_hold"]:+,.2f}円、模擬口座 {values["net"]:+,.2f}円、差 {values["gap"]:+,.2f}円')
    for key, label in zip(COMPONENTS, ("投資割合", "保有時期など", "同じ日の銘柄差", "約定価格", "費用")):
        print(label, f"{values[key]:+,.2f}円")
    print(f'同日・同額のETFにも同じ費用率を適用した場合の差 {values["matched_net_gap"]:+,.2f}円')


if __name__ == "__main__":
    main()
