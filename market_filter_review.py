"""相場条件の有無で、見送った模擬取引とその後の約定の違いを検算する。"""
from __future__ import annotations

import math
from functools import partial
from pathlib import Path
from statistics import mean, median

from dividend_replay import paired_account, verified
from signal_outcomes import averages, references, settlements
from swing import dividends
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest
from swing.loss_study import market_gate
from weekly_review import execute, prepare, source_parser
from weekly_trials import SEED, intraday_path

PARTS = ("excluded", "unlocked", "lost", "shared")


def attribution(all_rows, kept, base, gated):
    """条件ありから条件なしを引く。候補だけの参考騰落率は口座に含めない。"""
    raw, raw_ledger = settlements(all_rows, base)
    selected, gate_ledger = settlements(kept, gated)
    if not selected.keys() <= raw.keys() or base.start_yen != gated.start_yen:
        raise ValueError("両口座の候補または元本が一致しません")
    parts = dict.fromkeys(PARTS, 0.0)
    fills = dict.fromkeys(PARTS, 0)
    for key, before in raw.items():
        after = selected.get(key)
        held = before["status"] == "filled"
        retained = after is not None and after["status"] == "filled"
        if not held and not retained:
            continue
        if after is None:
            part = "excluded"
        elif held and retained:
            part = "shared"
        else:
            part = "lost" if held else "unlocked"
        parts[part] += (after["net"] if retained else 0) - (before["net"] if held else 0)
        fills[part] += 1
    delta = gate_ledger.net - raw_ledger.net
    if not math.isclose(delta, sum(parts.values()), abs_tol=1e-6):
        raise ValueError("相場条件の損益差と約定の内訳が一致しません")
    return dict(base=raw_ledger.net, filtered=gate_ledger.net, delta=delta,
                base_fills=fills["excluded"] + fills["lost"] + fills["shared"],
                filtered_fills=fills["unlocked"] + fills["shared"],
                drawdown_delta=COSTS.net_account(gated).max_drawdown - COSTS.net_account(base).max_drawdown,
                fills=fills, **parts)


def summarize(rows):
    if not rows:
        raise ValueError("比較経路が必要です")
    missing = sum(not row["base_fills"] or not row["filtered_fills"] for row in rows)
    if missing:
        return dict(status="no_fills", missing=missing)
    means = {k: mean(row[k] for row in rows) for k in ("base", "filtered", "delta", *PARTS)}
    if not math.isclose(means["delta"], sum(means[k] for k in PARTS), abs_tol=1e-6):
        raise ValueError("平均の内訳が一致しません")
    return dict(status="complete", means=means,
                median_delta=median(r["delta"] for r in rows),
                median_drawdown_delta=median(r["drawdown_delta"] for r in rows),
                better=sum(r["delta"] > 1e-6 for r in rows),
                worse=sum(r["delta"] < -1e-6 for r in rows))


def with_income(base, gated, payments, price):
    a, b = (paired_account(account, payments) for account in (base, gated))
    for key, item in (("base", a), ("filtered", b)):
        if not math.isclose(item["price"]["profit"], price[key], abs_tol=1e-6):
            raise ValueError("対応する価格損益が違います")
    income = b["income"] - a["income"]
    delta = b["total"]["profit"] - a["total"]["profit"]
    if not math.isclose(delta, price["delta"] + income, abs_tol=1e-6):
        raise ValueError("配当込み損益の差と内訳が違います")
    return dict(base=a["total"]["profit"], filtered=b["total"]["profit"], delta=delta,
                base_income=a["income"], filtered_income=b["income"], income_delta=income,
                drawdown_delta=b["total"]["drawdown"] - a["total"]["drawdown"])


def income_summary(rows):
    if any(not r["base_fills"] or not r["filtered_fills"] for r in rows):
        return dict(status="no_fills")
    cash = [r["with_income"] for r in rows]
    return dict(status="complete", medians={k: median(r[k] for r in cash) for k in cash[0]},
                means={k: mean(r[k] for r in cash) for k in cash[0]},
                better=sum(r["delta"] > 1e-6 for r in cash), worse=sum(r["delta"] < -1e-6 for r in cash),
                losses={key: sum(r[key] < -1e-6 for r in cash) for key in ("base", "filtered")})


def experiment(market, start, end, *, paths=PATHS, cash=None):
    if type(paths) is not int or paths <= 0:
        raise ValueError("正の経路数が必要です")
    data, days, stamp = prepare(market, start, end)
    payments = verified(cash, days, set(data)) if cash is not None else None
    original = portfolios(data, days)[WIDTH]
    filtered = market_gate(data[BENCHMARK_CODE], original)
    all_rows = references(data, days, original)
    passed = {r.date for r in filtered if r.picks}
    kept = {key: row for key, row in all_rows.items() if key[0] in passed}
    if list(kept) != [(r.date, p.code) for r in filtered for p in r.picks]:
        raise ValueError("相場条件は同一日の全候補に適用してください")
    rejected = [v for k, v in all_rows.items() if k not in kept]
    available = {c: set(days) for c in data}
    rows = []
    for i in range(paths):
        order = intraday_path(i)
        base = checked_account(data, original, order, days, available, None)
        gated = checked_account(data, filtered, order, days, available, None)
        row = attribution(all_rows, kept, base, gated)
        if payments is not None:
            row["with_income"] = with_income(base, gated, payments, row)
        rows.append(row)
    extra = dict(payouts=digest(cash), with_income=income_summary(rows)) if payments is not None else {}
    return dict(start=start, date=end, data=stamp, stage="retrospective", model_calls=0,
                bps=COSTS.slippage_bps, seed=SEED, paths=paths, sessions=len(days),
                kept=averages(list(kept.values())), rejected=averages(rejected),
                passed_days=sorted(passed), rejected_days=sorted({v["signal"] for v in rejected}),
                summary=summarize(rows), paired=rows, **extra)


def main(argv=None):
    parser = source_parser(__doc__)
    parser.add_argument("--dividends", type=Path)
    args = parser.parse_args(argv)
    if args.demo and args.dividends:
        parser.error("デモに外部の配当資料を指定できません")
    try:
        cash = dividends.load_payments(args.dividends) if args.dividends else None
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    result = execute(partial(experiment, cash=cash), parser, args)
    print("事後検証", result["start"], result["date"], result["paths"], "経路")
    for label, key in (("通過", "kept"), ("見送り", "rejected")):
        row = result[key]["5"]
        print(label, "5日評価", row["n"], "件、未到達", row["pending"], "件")
    summary = result["summary"]
    if summary["status"] == "complete":
        print(f"価格損益の差の中央値 {summary['median_delta']:+,.0f}円")
        if "with_income" in result:
            print(f"配当込みの差の中央値 {result['with_income']['medians']['delta']:+,.0f}円")
    else:
        print("約定がない経路があり比較保留")


if __name__ == "__main__":
    main()
