"""候補が出た後の参考騰落率を、模擬口座での処理と銘柄・日ごとに照合する。"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from statistics import mean

from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS
from swing.loss_study import breakdown, market_gate
from weekly_review import command, net_change, prepare

HORIZONS = (1, 5, 20)


def references(data, days, records):
    if [r.date for r in records] != days:
        raise ValueError("対象日の候補が一意にそろっていません")
    lookup = {code: {b.date: b for b in series} for code, series in data.items()}
    bench = lookup[BENCHMARK_CODE]
    rows = {}
    for i, rec in enumerate(records):
        if not rec.picks:
            continue
        codes = [p.code for p in rec.picks]
        if (len(set(codes)) != len(codes) or BENCHMARK_CODE in codes or any(c not in lookup for c in codes)
                or any(p.category != "buy" for p in rec.picks)):
            raise ValueError("対象日の候補が不正です")
        peers = sorted(set(data) - set(codes) - {BENCHMARK_CODE})
        for c in codes:
            rows[rec.date, c] = dict(signal=rec.date, code=c, peers=len(peers), windows={})
        for h in HORIZONS:
            if i + h >= len(days):
                continue
            entry, end = days[i + 1], days[i + h]
            etf = bench[end].ac / bench[entry].ao - 1
            peer = mean(net_change(lookup[c][entry], lookup[c][end]) for c in peers) if peers else None
            for c in codes:
                stock = net_change(lookup[c][entry], lookup[c][end])
                rows[rec.date, c]["windows"][str(h)] = dict(entry=entry, end=end, stock=stock, etf=etf,
                                                            excess=stock - etf, peer=peer,
                                                            peer_gap=stock - peer if peers else None)
    return rows


def averages(rows):
    """各日を1票とする場合も、他社のない日の差は母数から除く。"""
    result = {}
    for h in map(str, HORIZONS):
        daily = defaultdict(list)
        for row in rows:
            if h in row["windows"]:
                daily[row["signal"]].append(row["windows"][h])
        sample = [item for group in daily.values() for item in group]
        per_signal, per_day = {}, {}
        for field in ("stock", "etf", "excess", "peer", "peer_gap"):
            values = [item[field] for item in sample if item[field] is not None]
            groups = [mean(item[field] for item in group) for group in daily.values()
                      if group[0][field] is not None]
            per_signal[field] = mean(values) if values else None
            per_day[field] = mean(groups) if groups else None
        result[h] = dict(n=len(sample), days=len(daily), pending=len(rows) - len(sample),
                         peer_n=sum(item["peer"] is not None for item in sample),
                         peer_days=sum(group[0]["peer"] is not None for group in daily.values()),
                         per_signal=per_signal, per_day=per_day)
    return result


def settlements(rows, account):
    """1候補は1分類。実際に模擬約定した分の円損益だけで口座を検算する。"""
    entries = {}

    def add(key, status, reason, **extra):
        if key not in rows or key in entries:
            raise ValueError("候補に対応しない処理、または処理の重複があります")
        entries[key] = dict(signal=key[0], code=key[1], status=status, reason=reason, **extra)

    for day, code, reason in account.skipped:
        add((day, code), "skipped", reason)
    for trade in account.trades:
        key = trade.signal_date, trade.code
        r = trade.result
        if r.code != trade.code:
            raise ValueError("注文と約定の銘柄が違います")
        if not r.filled:
            if r.reason not in ("not_filled", "pending", "split"):
                raise ValueError("未約定の区分を確認してください")
            add(key, r.reason, r.reason)
            continue
        if r.reason not in ("stop", "gap", "open", "split"):
            raise ValueError("約定後の区分を確認してください")
        gross = (r.exit_price - r.fill_price) * trade.shares
        fees = COSTS.estimate(replace(account, trades=[trade]))
        add(key, "filled", r.reason, entry=r.fill_date, end=r.exit_date, shares=trade.shares,
            gross=gross, fees=fees, net=gross - fees)
    if rows.keys() != entries.keys():
        raise ValueError("処理結果のない候補があります")
    ledger = breakdown(account, COSTS, None)
    if not math.isclose(ledger.net, sum(item.get("net", 0) for item in entries.values()), abs_tol=1e-6):
        raise ValueError("費用控除後の口座損益が一致しません")
    return entries, ledger


def reconcile(rows, account):
    entries, ledger = settlements(rows, account)
    grouped = defaultdict(list)
    for key in rows:
        grouped[entries[key]["status"]].append(rows[key])
    return dict(counts=dict(Counter(item["status"] for item in entries.values())),
                net=ledger.net, breakdown=asdict(ledger), entries=[entries[key] for key in rows],
                by_status={name: averages(group) for name, group in grouped.items()})


def experiment(market, start, end):
    data, days, stamp = prepare(market, start, end)
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    rows = references(data, days, records)
    available = {c: set(days) for c in data}
    paths = {}
    for order in ("low_first", "high_first"):
        account = checked_account(data, records, order, days, available, None)
        paths[order] = reconcile(rows, account)
    signals = list(rows.values())
    return dict(date=end, start=start, data=stamp, bps=COSTS.slippage_bps, stage="retrospective",
                model_calls=0, sessions=len(days), signals=signals, summary=averages(signals), paths=paths)


def main(argv=None):
    result = command(experiment, __doc__, argv)
    print("事後検証", result["start"], result["date"], len(result["signals"]), "候補")
    for h, row in result["summary"].items():
        vals = row["per_signal"]
        scores = (f"参考騰落 {vals['stock']:+.2%}、ETFとの差 {vals['excess'] * 100:+.2f}ポイント"
                  if row["n"] else "保留")
        print(f"{h}日目　{row['n']}件（対象日{row['days']}日）、未到達{row['pending']}件　{scores}")
    for name, row in result["paths"].items():
        net = f"{row['net']:+,.0f}円" if row["counts"].get("filled") else "約定なし"
        print(name, row["counts"], net)


if __name__ == "__main__":
    main()
