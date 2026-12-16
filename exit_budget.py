"""売り方ごとに同じ予算から株数・余力を計算し直す。研究用。"""
from __future__ import annotations

from dataclasses import asdict, replace
from functools import partial
from statistics import mean, median

from dividend_replay import benchmark_income, verified
from exit_replay import atr_width, fixed, run
from swing import dividends
from swing.account import simulate_account
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios, validate_prices
from swing.forward import COSTS, PATHS, digest
from swing.loss_study import market_gate
from swing.paper import simulate_ifd
from swing.sizing import SizingParams, shares
from weekly_review import prepare
from weekly_trials import SEED, intraday_path


def resize(data, records, rules, sp, kind):
    if kind not in {"fixed", "atr"}:
        raise ValueError("比較する売り方を確認してください")
    positions = {code: {b.date: i for i, b in enumerate(bars)} for code, bars in data.items()}
    updated, excluded = [], 0
    for rec in records:
        picks = []
        for p in rec.picks:
            if p.category != "buy":
                continue
            width = (p.limit * rules.stop_pct / 100 if kind == "fixed"
                     else atr_width(data[p.code], positions[p.code][rec.date], rules))
            stop = p.limit - width
            n = shares(p.limit, stop, sp.capital_yen, sp) if stop > 0 else 0
            if n < sp.lot:
                excluded += 1
                continue
            picks.append(replace(p, shares=n, stop=stop, trail_width=width))
        updated.append(replace(rec, picks=picks))
    return updated, excluded


def sell(series, i, pick, fill, order, *, rules, kind):
    if kind == "fixed":
        return fixed(series, i, fill, rules, order)
    stop = fill.fill_price - pick.trail_width
    if stop <= 0:
        raise ValueError("ATRの損切り価格が正になりません")
    return simulate_ifd(series, i, pick.limit, stop, pick.trail_width, order)


def stats(account, benchmark):
    account = COSTS.net_account(account)
    fills = [t for t in account.trades if t.result.filled]
    net = account.last - account.start_yen
    return dict(net=net, drawdown=account.max_drawdown, excess=net / account.start_yen - benchmark,
                fills=len(fills), open=sum(t.result.reason == "open" for t in fills),
                skipped=len(account.skipped))


def compare(data, days, records, payments, rules, paths, cash):
    if type(paths) is not int or paths < 1 or not days or [r.date for r in records] != days:
        raise ValueError("経路数または営業日が不正です")
    sp = SizingParams()
    available = {c: {b.date for b in bars} for c, bars in data.items()}
    if any(not set(days) <= dates or max(dates) != days[-1] for dates in available.values()):
        raise ValueError("比較期間の日足を確認してください")
    bench = [b for b in data[BENCHMARK_CODE] if b.date >= days[0]]
    benchmark, units = benchmark_income(bench, payments, cash)
    variants = {k: resize(data, records, rules, sp, k) for k in ("fixed", "atr")}
    results = {k: [] for k in ("original", *variants)}
    for trial in range(paths):
        order = intraday_path(trial)
        control = checked_account(data, records, order, days, available, payments)
        results["original"].append(stats(control, benchmark))
        for name, (recs, _) in variants.items():
            account = simulate_account(data, recs, sp, order=order, after_fill=partial(sell, rules=rules, kind=name))
            if any(t.result.reason == "missing_session" for t in account.trades):
                raise ValueError("翌営業日が欠けています")
            validate_prices(account, days, available)
            results[name].append(stats(dividends.credit(account, payments), benchmark))
    summaries = {}
    for name, rows in results.items():
        missing = sum(r["fills"] == 0 for r in rows)
        item = dict(excluded=0 if name == "original" else variants[name][1], missing=missing)
        summaries[name] = item
        if missing:
            continue
        item["means"] = {k: mean(r[k] for r in rows) for k in rows[0]}
        item["worst_drawdown"] = max(r["drawdown"] for r in rows)
        item["above_benchmark"] = sum(r["excess"] > 0 for r in rows)
        if name != "original" and all(r["fills"] for r in results["original"]):
            delta = [a["net"] - b["net"] for a, b in zip(rows, results["original"])]
            item.update(median_delta=median(delta), positive_paths=sum(d > 1e-6 for d in delta))
    return dict(accounts=summaries, benchmark=benchmark, benchmark_units=units,
                samples_sha256=digest(results), sizing=asdict(sp))


def experiment(market, start, end, *, cash, rules, paths=PATHS):
    data, days, stamp = prepare(market, start, end)
    payments = verified(cash, days, set(data))
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    return dict(date=end, start=start, data=stamp, stage="budget_retrospective", model_calls=0,
                paths=paths, seed=SEED, path_method="sha256-code-day-v1", costs=asdict(COSTS),
                payouts=digest(cash), rules=asdict(rules), **compare(data, days, records, payments, rules, paths, cash))


def main(argv=None):
    report = run(experiment, __doc__, argv)
    print(report["start"], report["date"], "経路数", report["paths"], f'1306 {report["benchmark"]:+.2%}')
    print("仮の模擬口座の経路平均　税引前配当・費用・期末保有込み")
    for name, item in report["accounts"].items():
        if item["missing"]:
            print(name, "未約定の経路あり、比較保留", item["missing"])
            continue
        v = item["means"]
        print(f'{name} {v["net"]:+,.0f}円　平均最大下落 {v["drawdown"]:.2%}　'
              f'1306との差 {100*v["excess"]:+.2f}pt　約定 {v["fills"]:.1f}件　'
              f'期末保有 {v["open"]:.1f}件　単元未満等の除外 {item["excluded"]}件')


if __name__ == "__main__":
    main()
