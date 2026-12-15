"""前週の損失・見送りに対する2つの仮説を、独立した口座で比較する。"""
from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import date, timedelta
from functools import cache
from statistics import median

from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest
from swing.loss_study import market_gate
from weekly_review import account_weeks, command, prepare, week

SEED = 1215000
CAPACITY = {"持てる数の上限", "1日に新しく買う数の上限", "現金が足りない"}


def intraday_path(trial):
    """期間を延長しても同じ試行・銘柄・日付の高安順序を維持する。"""
    @cache
    def order(code, day):
        key = f"{SEED + trial}/{code}/{day}".encode("ascii")
        return "high_first" if hashlib.sha256(key).digest()[0] & 1 else "low_first"

    return order


def strength(data, records):
    """複数候補の日だけ、当日までの20日騰落率を比較する。"""
    indices = {b.date: i for i, b in enumerate(data[BENCHMARK_CODE])}
    ranked = {}
    for rec in records:
        if len(rec.picks) < 2:
            continue
        i = indices[rec.date]
        if i < 20:
            raise ValueError("20営業日前までの履歴が必要です")

        def priority(pick):
            bars = data[pick.code]
            return -bars[i].ac / bars[i - 20].ac, pick.code

        ranked[rec.date] = replace(rec, picks=sorted(rec.picks, key=priority))
    return ranked


def previous(records, weeks):
    """当週の情報と、まる一週抜けた以前の情報を使わない。"""
    current = None
    avoid, promote = set(), False
    for rec in records:
        current_week = week(rec.date)
        if current_week != current:
            prior = week((date.fromisoformat(rec.date) - timedelta(days=7)).isoformat())
            last = weeks[prior] if prior == current else {}
            current = current_week
            avoid = {c for c, yen in last.get("by_code", {}).items() if yen < 0}
            promote = any(x["reason"] in CAPACITY and x["excess"] > 0
                          for x in last.get("opportunities", ()))
        yield rec, prior, last, avoid, promote


def next_week(records, weeks, ranked):
    """対照の前週だけを読み、翌週の全候補に適用する。同じ週の成績は使わない。"""
    pause, reorder, changes = [], [], []
    for rec, prior, _, avoid, promote in previous(records, weeks):
        retained = [p for p in rec.picks if p.code not in avoid]
        ordered = ranked.get(rec.date, rec) if promote else rec
        pause.append(replace(rec, picks=retained))
        reorder.append(ordered)
        if len(retained) != len(rec.picks) or ordered.picks != rec.picks:
            changes.append(dict(date=rec.date, based_on=prior,
                                withheld=[p.code for p in rec.picks if p.code in avoid],
                                reordered=[p.code for p in ordered.picks] if ordered.picks != rec.picks else []))
    return {"pause": pause, "rank": reorder}, changes


def metrics(account, changed):
    net = COSTS.net_account(account)
    return dict(profit=net.last - net.start_yen, drawdown=net.max_drawdown,
                fills=sum(t.result.filled for t in account.trades), changed=changed)


def paired(base, alt):
    if (not base or len(base) != len(alt) or len({a["trial"] for a in base}) != len(base)
            or any(a["trial"] != b["trial"] for a, b in zip(base, alt))):
        raise ValueError("比較する経路が対応していません")
    missing = sum(not a["fills"] or not b["fills"] for a, b in zip(base, alt))
    if missing:
        return dict(status="no_fills", missing=missing)
    gaps = [b["profit"] - a["profit"] for a, b in zip(base, alt)]
    draws = [b["drawdown"] - a["drawdown"] for a, b in zip(base, alt)]
    better = sum(v > 1e-6 for v in gaps)
    worse = sum(v < -1e-6 for v in gaps)
    verdict = "hold"
    if all(not row["changed"] for row in alt):
        verdict = "no_change"
    elif median(gaps) > 1e-6 and median(draws) <= 0:
        verdict = "retest"
    return dict(status=verdict, delta=median(gaps), drawdown_delta=median(draws),
                better=better, worse=worse, tied=len(gaps) - better - worse)


def simulate(data, days, records, paths):
    if type(paths) is not int or paths <= 0:
        raise ValueError("経路数は正の整数で指定してください")
    ranked = strength(data, records)
    available = {c: set(days) for c in data}
    samples = {k: [] for k in ("base", "pause", "rank")}
    trace = []
    for trial in range(paths):
        order = intraday_path(trial)

        def replay(rows):
            return checked_account(data, rows, order, days, available, None)

        base = replay(records)
        samples["base"].append(dict(trial=trial, **metrics(base, 0)))
        weeks = account_weeks(base, data, days)["weeks"]
        variants, changes = next_week(records, weeks, ranked)
        if trial == 0:
            trace = changes
        for name, rows in variants.items():
            field = "withheld" if name == "pause" else "reordered"
            changed = sum(bool(e[field]) for e in changes)
            acct = replay(rows) if changed else base
            samples[name].append(dict(trial=trial, **metrics(acct, changed)))
    return dict(accounts=summarize(samples), first_path_changes=trace, samples_digest=digest(samples))


def summarize(samples, compare=paired):
    summary = {}
    for name, rows in samples.items():
        filled = all(r["fills"] for r in rows)
        profits = [r["profit"] for r in rows]
        summary[name] = dict(fills=median(r["fills"] for r in rows),
                             days_changed=median(r["changed"] for r in rows),
                             profit=median(profits) if filled else None,
                             profit_range=[min(profits), max(profits)] if filled else None,
                             losses=sum(p < 0 for p in profits) if filled else None,
                             drawdown=median(r["drawdown"] for r in rows) if filled else None)
        if name != "base":
            summary[name]["comparison"] = compare(samples["base"], rows)
    return summary


def experiment(market, start, end, paths=PATHS):
    data, days, stamp = prepare(market, start, end)
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    return dict(date=end, start=start, data=stamp, seed=SEED, paths=paths, path_method="sha256-code-day-v1",
                stage="retrospective", model_calls=0, bps=COSTS.slippage_bps,
                **simulate(data, days, records, paths))


def main(argv=None):
    result = command(experiment, __doc__, argv)
    print("研究用の事後比較", result["start"], result["date"], result["paths"], "通り")
    for name, row in result["accounts"].items():
        label = {"base": "対照", "pause": "前週損失銘柄の再購入抑制", "rank": "候補順の変更"}[name]
        pnl = row["profit"]
        value = "保留" if pnl is None else f"損益中央値 {pnl:+,.0f}円、赤字 {row['losses']}通り"
        print(label, value, "変更日数の中央値", row["days_changed"])
        if "comparison" in row:
            comp = row["comparison"]
            if comp["status"] == "no_fills":
                print(f"  約定のない経路が{comp['missing']}通りのため比較保留")
            else:
                verdict = {"hold": "保留", "retest": "再検証候補", "no_change": "変更なし"}
                print(f"  差額中央値 {comp['delta']:+,.0f}円、改善 {comp['better']}、"
                      f"悪化 {comp['worse']}、同額 {comp['tied']}、{verdict[comp['status']]}")


if __name__ == "__main__":
    main()
