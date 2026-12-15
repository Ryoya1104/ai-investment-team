"""同日の候補順が、注文・約定と期末の模擬残高に与える影響を測る。"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import replace
from itertools import permutations, product
from statistics import median

from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest
from swing.loss_study import market_gate
from weekly_review import command, prepare
from weekly_trials import SEED, intraday_path, metrics, paired, strength, summarize

ORDER_LIMIT = 32


def shuffled(rec, trial):
    """別の日に候補が増減しても、当日のくじを変えない。"""
    def priority(pick):
        key = f"order/{SEED + trial}/{rec.date}/{pick.code}".encode("ascii")
        return hashlib.sha256(key).digest(), pick.code

    return replace(rec, picks=sorted(rec.picks, key=priority))


def decisions(account):
    orders, fills = defaultdict(list), defaultdict(list)
    for t in account.trades:
        position = (t.code, t.shares)
        orders[t.signal_date].append(position)
        if t.result.filled:
            fills[t.signal_date].append(position)
    return orders, fills


def changed_days(before, after):
    return sum(before.get(day) != after.get(day) for day in before.keys() | after.keys())


def contrast(base, other):
    result = paired(base, other)
    # これは並び順への依存の診断。良かった順を再検証候補にしない。
    if result["status"] in ("retest", "hold"):
        result["status"] = "compared"
    return result


def all_orders(records, multi):
    """小さい比較だけ、日ごとの候補順を漏れなく組み合わせる。"""
    count = 1
    for i in multi:
        for n in range(2, len(records[i].picks) + 1):
            count *= n
            if count > ORDER_LIMIT:
                return []
    variants = []
    for ordering in product(*(permutations(records[i].picks) for i in multi)):
        rows = records.copy()
        for i, picks in zip(multi, ordering):
            rows[i] = replace(records[i], picks=list(picks))
        variants.append(rows)
    return variants


def bounds(variants, profits):
    if not variants:
        return dict(status="over_limit", limit=ORDER_LIMIT)
    result = dict(orders=len(variants), cases=len(profits))
    if None in profits:
        return dict(result, status="no_fills", missing=profits.count(None))
    return dict(result, status="complete", profit_range=[min(profits), max(profits)],
                losses=sum(p < 0 for p in profits))


def simulate(data, days, records, paths):
    if type(paths) is not int or paths < 1:
        raise ValueError("経路数は正の整数で指定してください")
    if [r.date for r in records] != days:
        raise ValueError("比較する日と候補の日付が違います")
    for r in records:
        codes = [p.code for p in r.picks]
        if codes != sorted(set(codes)):
            raise ValueError("対照には重複のない銘柄コード昇順の候補が必要です")
    multi = [i for i, r in enumerate(records) if len(r.picks) > 1]
    available = {code: set(days) for code in data}
    reverse = records.copy()
    for i in multi:
        reverse[i] = replace(records[i], picks=records[i].picks[::-1])
    ranked = strength(data, records)
    momentum = [ranked.get(r.date, r) for r in records]
    samples = {k: [] for k in ("base", "reverse", "shuffle", "momentum")}
    isolated = {i: [] for i in multi}
    variants = all_orders(records, multi)
    profits = []
    for trial in range(paths):
        order = intraday_path(trial)
        accounts = {}

        def replay(rows):
            # この試行内では複数候補日の並び以外は同一。重なる組み合わせは一度だけ再生する。
            key = tuple(tuple(p.code for p in rows[i].picks) for i in multi)
            if key not in accounts:
                accounts[key] = checked_account(data, rows, order, days, available, None)
            return accounts[key]

        base = replay(records)
        baseline = dict(trial=trial, **metrics(base, 0))
        samples["base"].append(baseline)
        orders, fills = decisions(base)
        random_order = records.copy()
        for i in multi:
            random_order[i] = shuffled(records[i], trial)
        for name, rows in (("reverse", reverse), ("shuffle", random_order), ("momentum", momentum)):
            changed = sum(records[i].picks != rows[i].picks for i in multi)
            acct = replay(rows) if changed else base
            alt_orders, alt_fills = decisions(acct)
            samples[name].append(dict(trial=trial, **metrics(acct, changed),
                                      orders_changed=changed_days(orders, alt_orders),
                                      fills_changed=changed_days(fills, alt_fills)))

        for i in multi:
            # 1件も受けられない日は全候補が同じ制約を満たせず、並べ替えても変わらない。
            if days[i] not in orders:
                isolated[i].append(baseline)
                continue
            one_day = records.copy()
            one_day[i] = reverse[i]
            isolated[i].append(dict(trial=trial, **metrics(replay(one_day), 1)))

        for rows in variants:
            outcome = metrics(replay(rows), 0)
            profits.append(outcome["profit"] if outcome["fills"] else None)

    summary = summarize(samples, contrast)
    for name, rows in samples.items():
        if name == "base":
            continue
        summary[name].update(order_days=median(r["orders_changed"] for r in rows),
                             fill_days=median(r["fills_changed"] for r in rows))
    events = [dict(date=days[i], candidates=len(records[i].picks),
                   accepted_paths=sum(r["changed"] for r in rows),
                   comparison=contrast(samples["base"], rows)) for i, rows in isolated.items()]
    return dict(accounts=summary, isolated_reverse=events, exhaustive=bounds(variants, profits),
                samples_digest=digest(samples))


def experiment(market, start, end, paths=PATHS):
    data, days, stamp = prepare(market, start, end)
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    return dict(date=end, start=start, data=stamp, seed=SEED, paths=paths, path_method="sha256-code-day-v1",
                stage="retrospective", model_calls=0, bps=COSTS.slippage_bps,
                sessions=len(days), signals=sum(bool(r.picks) for r in records),
                **simulate(data, days, records, paths))


def main(argv=None):
    result = command(experiment, __doc__, argv)
    print("研究用の事後比較", result["start"], result["date"], result["paths"], "通り")
    print(f"候補あり {result['signals']}日、複数候補 {len(result['isolated_reverse'])}日")
    labels = {"base": "コード昇順", "reverse": "コード降順", "shuffle": "無作為順", "momentum": "20日騰落順"}
    for name, row in result["accounts"].items():
        pnl = row["profit"]
        value = "保留" if pnl is None else f"損益中央値 {pnl:+,.0f}円、赤字 {row['losses']}通り"
        print(labels[name], value)
        if name != "base":
            comp = row["comparison"]
            diff = f"{comp['delta']:+,.0f}円" if "delta" in comp else "保留"
            print(f"  差額中央値 {diff}、変更日数の中央値　並び {row['days_changed']:g}、"
                  f"注文 {row['order_days']:g}、約定 {row['fill_days']:g}")
    full = result["exhaustive"]
    if full["status"] == "complete":
        low, high = full["profit_range"]
        print(f"候補順 {full['orders']}通りを総当たり。赤字 {full['losses']}/{full['cases']}、"
              f"期末損益 {low:+,.0f}円〜{high:+,.0f}円")
    elif full["status"] == "no_fills":
        print(f"総当たりのうち約定のない組み合わせが{full['missing']}件のため保留")
    else:
        print(f"候補順が{ORDER_LIMIT}通りを超えるため総当たりを省略")


if __name__ == "__main__":
    main()
