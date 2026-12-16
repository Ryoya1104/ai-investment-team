"""同一の買い約定に対し、売り方だけを変えた税引前損益を事後比較する。"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace
from functools import partial
from pathlib import Path
from statistics import mean, median

from dividend_replay import verified
from swing import dividends
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest
from swing.indicators import locked_limit
from swing.loss_study import market_gate
from swing.paper import simulate_ifd
from weekly_review import execute, prepare, source_parser
from weekly_trials import SEED, intraday_path


@dataclass(frozen=True)
class Rules:
    stop_pct: float
    take_pct: float
    atr_days: int
    atr_multiple: float

    def __post_init__(self):
        if (type(self.atr_days) is not int or self.atr_days < 1 or self.stop_pct >= 100
                or any(not math.isfinite(n) or n <= 0 for n in (self.stop_pct, self.take_pct, self.atr_multiple))):
            raise ValueError("仮条件には正の有限値、損切りには100%未満の値が必要です")


def atr_width(series, i, rules):
    if i < rules.atr_days:
        raise ValueError("ATRの計算期間が不足しています")
    bars = series[i - rules.atr_days:i + 1]
    ranges = [max(b.ah, a.ac) - min(b.al, a.ac) for a, b in zip(bars, bars[1:])]
    width = rules.atr_multiple * mean(ranges) * series[i].c / series[i].ac
    if not math.isfinite(width) or width <= 0:
        raise ValueError("ATRの値幅が不正です")
    return width


def fixed(series, i, fill, rules, order):
    """約定後に固定した上下の水準で、同日内の先着順も調べる。"""
    lower = fill.fill_price * (100 - rules.stop_pct) / 100
    upper = fill.fill_price * (100 + rules.take_pct) / 100
    for j in range(i + 1, len(series)):
        b = series[j]
        if b.factor != 1:
            raise ValueError("分割をまたぐ比較は保留です")
        if locked_limit(b) and b.c < series[j - 1].c:
            continue
        if j > i + 1 and (b.o <= lower or b.o >= upper):
            return replace(fill, exit_date=b.date, exit_price=b.o, reason="gap" if b.o <= lower else "take")
        intraday = j == i + 1 and b.o > fill.fill_price
        high = b.c if intraday else b.h
        take_first = not intraday and order(b.code, b.date) == "high_first"
        if high >= upper and (b.l > lower or take_first):
            return replace(fill, exit_date=b.date, exit_price=upper, reason="take")
        if b.l <= lower:
            return replace(fill, exit_date=b.date, exit_price=lower, reason="stop")
    return replace(fill, exit_date=series[-1].date, exit_price=series[-1].c, reason="open")


def evaluate(result, shares, payments, index):
    if result.reason not in ("open", "stop", "take", "gap") or result.code not in payments:
        raise ValueError("決済条件または配当の確認が必要です")
    income = sum(v for d, v in payments[result.code].items() if result.fill_date < d <= result.exit_date)
    sold = result.reason != "open"
    turnover = result.fill_price + (result.exit_price if sold else 0)
    fees = COSTS.fee_yen * (1 + sold) + shares * turnover * COSTS.slippage_bps / 10000
    return dict(net=(result.exit_price - result.fill_price + income) * shares - fees,
                days=index[result.exit_date] - index[result.fill_date] + 1, reason=result.reason)


def paired(series, i, trade, limit, rules, order, payments, index):
    fill = trade.result
    width = atr_width(series, i, rules)
    if width >= fill.fill_price:
        raise ValueError("ATRの損切り価格が正になりません")
    results = dict(original=fill, fixed=fixed(series, i, fill, rules, order),
                   atr=simulate_ifd(series, i, limit, fill.fill_price - width, width, order))
    for r in results.values():
        if not r.filled or (r.code, r.fill_date, r.fill_price) != (trade.code, series[i + 1].date, fill.fill_price):
            raise ValueError("買い約定が一致しません")
    return {k: evaluate(r, trade.shares, payments, index) for k, r in results.items()}


def summarize(rows):
    if not rows:
        return {}
    out = {}
    for name in rows[0]:
        nets = [r[name]["net"] for r in rows]
        diff = [r[name]["net"] - r["original"]["net"] for r in rows]
        out[name] = dict(per_fill=mean(nets), delta=mean(diff), worst=min(nets),
                         holding=mean(r[name]["days"] for r in rows),
                         open=sum(r[name]["reason"] == "open" for r in rows),
                         gaps=sum(r[name]["reason"] == "gap" for r in rows))
    return out


def simulate(data, days, records, payments, rules, paths):
    if type(paths) is not int or paths < 1 or [r.date for r in records] != days:
        raise ValueError("経路数または営業日が不正です")
    limits = {}
    for record in records:
        for p in record.picks:
            if p.category == "buy":
                key = record.date, p.code
                if key in limits:
                    raise ValueError("同じ日の買い候補が重複しています")
                limits[key] = p.limit
    index = {d: i for i, d in enumerate(days)}
    positions = {code: {b.date: i for i, b in enumerate(bars)} for code, bars in data.items()}
    available = {code: set(pos) for code, pos in positions.items()}
    if any(not set(days) <= dates for dates in available.values()):
        raise ValueError("比較期間の日足が不足しています")
    samples = []
    for trial in range(paths):
        order = intraday_path(trial)
        account = checked_account(data, records, order, days, available, payments)
        net = COSTS.net_account(account).last - account.start_yen
        rows = [paired(data[t.code], positions[t.code][t.signal_date], t, limits[t.signal_date, t.code],
                       rules, order, payments, index) for t in account.trades if t.result.filled]
        if not math.isclose(net, sum(r["original"]["net"] for r in rows), abs_tol=1e-6):
            raise ValueError("対照口座と取引別の損益が一致しません")
        samples.append(dict(fills=len(rows), values=summarize(rows)))
    missing = sum(not s["fills"] for s in samples)
    if missing:
        return dict(status="no_fills", missing=missing)
    means = {}
    for name, fields in samples[0]["values"].items():
        items = [s["values"][name] for s in samples]
        means[name] = {key: mean(r[key] for r in items) for key in fields}
        means[name]["median_delta"] = median(r["delta"] for r in items)
        means[name]["positive_paths"] = sum(r["delta"] > 1e-6 for r in items)
    return dict(status="complete", fills=sorted({s["fills"] for s in samples}),
                means=means, samples_sha256=digest(samples))


def experiment(market, start, end, *, cash, rules, paths=PATHS):
    data, days, stamp = prepare(market, start, end)
    payments = verified(cash, days, set(data))
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    return dict(date=end, start=start, data=stamp, stage="paired_retrospective", model_calls=0,
                paths=paths, seed=SEED, path_method="sha256-code-day-v1", costs=asdict(COSTS),
                payouts=digest(cash), rules=asdict(rules), **simulate(data, days, records, payments, rules, paths))


def run(experiment_fn, description, argv):
    parser = source_parser(description)
    parser.add_argument("--dividends", type=Path, required=True)
    parser.add_argument("--stop-pct", type=float, required=True)
    parser.add_argument("--take-pct", type=float, required=True)
    parser.add_argument("--atr-days", type=int, required=True)
    parser.add_argument("--atr-multiple", type=float, required=True)
    args = parser.parse_args(argv)
    try:
        cash = dividends.load_payments(args.dividends)
        rules = Rules(args.stop_pct, args.take_pct, args.atr_days, args.atr_multiple)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    return execute(partial(experiment_fn, cash=cash, rules=rules), parser, args)


def main(argv=None):
    result = run(experiment, __doc__, argv)
    if result["status"] != "complete":
        print("約定のない経路があるため保留", result["missing"])
        return
    print(result["start"], result["date"], "約定件数", result["fills"], "経路数", result["paths"])
    print("事後研究　同じ買い約定の1件平均。配当・費用・未決済評価込み。資金の再配分なし。")
    for name, row in result["means"].items():
        print(f'{name} {row["per_fill"]:+,.1f}円　従来比 {row["delta"]:+,.1f}円　'
              f'平均保有 {row["holding"]:.1f}日　平均未決済 {row["open"]:.1f}件')


if __name__ == "__main__":
    main()
