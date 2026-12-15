"""通常の候補を優先したまま、上昇継続中の反発を追加する効果を事後検証する。"""
from __future__ import annotations

from dataclasses import asdict, replace
from functools import partial
from pathlib import Path
from statistics import median

from dividend_replay import benchmark_income, verified
from swing import dividends
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest
from swing.indicators import sma
from swing.lead import exit_values
from swing.loss_study import market_gate
from swing.order_slip import make_slip
from swing.paper import DayRecord, Pick
from swing.screen import ScreenParams, common_exclusion, is_trend
from swing.sizing import SizingParams
from weekly_review import execute, prepare, source_parser
from weekly_trials import SEED, intraday_path, metrics, summarize

PARAMS = ScreenParams(screen_stop_pct=None)


def rebound(series, i, params=PARAMS):
    if i < max(params.short_ma, params.long_ma) or common_exclusion(series, i, params):
        return False
    prior, today = series[i - 1], series[i]
    return (today.ac > prior.ac and today.al <= sma(series, i - 1, params.short_ma)
            and is_trend(series, i - 1, params) and is_trend(series, i, params))


def pullbacks(data, days):
    rows = {d: DayRecord(d) for d in days}
    sizing = SizingParams()
    for code in sorted(set(data) - {BENCHMARK_CODE}):
        series = data[code]
        previous = False
        for i, bar in enumerate(series):
            if bar.date > days[-1]:
                break
            if i + 1 < len(series) and series[i + 1].date < days[0]:
                continue
            exits = exit_values(series, i) if rebound(series, i) else None
            slip = make_slip(code, "", bar.c, *exits, sizing.capital_yen, sizing) if exits else None
            fresh, previous = bool(slip) and not previous, bool(slip)
            if fresh and bar.date in rows:
                rows[bar.date].picks.append(Pick(code, "buy", slip.limit, slip.stop, slip.trail_width, slip.shares))
    return market_gate(data[BENCHMARK_CODE], list(rows.values()))


def combine(base, proposed):
    merged, extra = [], set()
    overlap = 0
    for old, new in zip(base, proposed, strict=True):
        if old.date != new.date:
            raise ValueError("候補の日付が一致しません")
        present = {p.code for p in old.picks}
        if len(present) != len(old.picks) or len({p.code for p in new.picks}) != len(new.picks):
            raise ValueError("同日の同一候補が重複しています")
        additions = sorted((p for p in new.picks if p.code not in present), key=lambda p: p.code)
        overlap += len(new.picks) - len(additions)
        extra.update((old.date, p.code) for p in additions)
        merged.append(replace(old, picks=old.picks + additions))
    return merged, extra, overlap


def fills(account):
    return {(t.signal_date, t.code) for t in account.trades if t.result.filled}


def compare(data, days, base, proposed, paths, payments=None):
    if type(paths) is not int or paths <= 0 or [r.date for r in base] != days:
        raise ValueError("経路数または営業日が不正です")
    combined, extra, overlap = combine(base, proposed)
    changed = len({day for day, _ in extra})
    available = {code: set(days) for code in data}
    samples = {"base": [], "augmented": []}
    shifts = []
    held = set()
    for trial in range(paths):
        order = intraday_path(trial)
        original = checked_account(data, base, order, days, available, payments)
        augmented = checked_account(data, combined, order, days, available, payments) if extra else original
        for key, account, amended in (("base", original, 0), ("augmented", augmented, changed)):
            samples[key].append(dict(trial=trial, **metrics(account, amended)))
        old, new = fills(original), fills(augmented)
        held.update(code for _, code in old | new)
        shifts.append(dict(extra_fills=len(new & extra), displaced=len(old - new),
                           gained_existing=len(new - old - extra)))
    return dict(accounts=summarize(samples), overlap=overlap, added=len(extra),
                fill_changes={k: median(r[k] for r in shifts) for k in shifts[0]},
                held=sorted(held), samples_digest=digest([samples, shifts]),
                signals=[dict(date=d, code=c) for d, c in sorted(extra)])


def experiment(market, start, end, *, paths=PATHS, cash=None):
    data, days, stamp = prepare(market, start, end)
    base = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    proposals = pullbacks(data, days)
    payments = verified(cash, days, set(data)) if cash is not None else None
    bench = [b for b in data[BENCHMARK_CODE] if b.date >= start]
    benchmark = (benchmark_income(bench, payments, cash)[0] if payments is not None
                 else bench[-1].ac / bench[0].ac - 1)
    return dict(date=end, start=start, data=stamp, stage="retrospective", model_calls=0,
                paths=paths, seed=SEED, path_method="sha256-code-day-v1", bps=COSTS.slippage_bps,
                screen=asdict(PARAMS), payouts=digest(cash) if payments is not None else None,
                benchmark=benchmark, original=sum(len(r.picks) for r in base),
                **compare(data, days, base, proposals, paths, payments))


def main(argv=None):
    parser = source_parser(__doc__)
    parser.add_argument("--dividends", type=Path)
    args = parser.parse_args(argv)
    if args.demo and args.dividends:
        parser.error("デモに配当資料を付けられません")
    try:
        cash = dividends.load_payments(args.dividends) if args.dividends else None
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    result = execute(partial(experiment, cash=cash), parser, args)
    print("事後試算", result["start"], result["date"], "価格のみ" if cash is None else "配当込み")
    print("元の候補", result["original"], "重複", result["overlap"], "追加", result["added"])
    change = result["fill_changes"]
    print("約定数の中央値　追加分", change["extra_fills"], "従来分の減少", change["displaced"],
          "従来分の増加", change["gained_existing"])
    for name, row in result["accounts"].items():
        value = "保留" if row["profit"] is None else f'{row["profit"]:+,.2f}円'
        print("対照" if name == "base" else "反発を追加", value)
    gap = result["accounts"]["augmented"]["comparison"]
    if "delta" in gap:
        print(f'差額中央値 {gap["delta"]:+,.2f}円、最大下落率の差 {100*gap["drawdown_delta"]:+.2f}ポイント')


if __name__ == "__main__":
    main()
