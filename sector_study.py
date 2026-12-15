"""同業他社の値動きを使う候補順と見送りを、無作為の対照と事後比較する。"""
from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import date
from functools import partial
from pathlib import Path
from statistics import median

from candidate_order import changed_days, contrast, decisions, shuffled
from dividend_replay import benchmark_income, source_url, verified
from swing import dividends
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest
from swing.loss_study import market_gate
from weekly_review import execute, prepare, source_parser
from weekly_trials import SEED, intraday_path, metrics, summarize

LOOKBACK = 20
MIN_PEERS = 2
ROUNDING = 1e-12


def load_map(path, source):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("業種表のキーが重複しています")
        return dict(pairs)

    doc = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(doc, dict) or doc.get("sha256") != hashlib.sha256(source.read_bytes()).hexdigest():
        raise ValueError("業種表と出典ファイルが一致しません")
    return doc


def sectors(doc, start, codes):
    for key in ("as_of", "available_by"):
        if (not isinstance(doc, dict) or not isinstance(doc.get(key), str)
                or date.fromisoformat(doc[key]).isoformat() != doc[key]):
            raise ValueError("業種表の基準日・入手可能日の形式が不正です")
    if not doc["as_of"] <= doc["available_by"] < start:
        raise ValueError("開始前に利用できた業種表が必要です")
    if not source_url(doc.get("source")):
        raise ValueError("業種表の出典が必要です")
    rows = doc.get("classifications")
    if not isinstance(rows, dict) or rows.keys() != set(codes) - {BENCHMARK_CODE}:
        raise ValueError("業種表は比較ETFを除く全銘柄に合わせてください")
    result = {}
    for code, item in rows.items():
        if (not isinstance(item, dict) or type(item.get("page")) is not int or item["page"] < 1
                or not isinstance(item.get("sector"), str) or not item["sector"].strip()):
            raise ValueError(f"{code} の業種または出典ページを確認してください")
        result[code] = item["sector"].strip()
    return result


def signals(data, records, groups):
    indices = {b.date: i for i, b in enumerate(data[BENCHMARK_CODE])}
    peers = {c: sorted(k for k in groups if k != c and groups[k] == group) for c, group in groups.items()}
    events = []
    for rec in records:
        if not rec.picks:
            continue
        codes = [p.code for p in rec.picks]
        if codes != sorted(set(codes)):
            raise ValueError("対照には重複のないコード昇順の候補が必要です")
        i = indices[rec.date]
        if i < LOOKBACK:
            raise ValueError("同業他社を比較するための履歴不足")

        def change(code):
            series = data[code]
            return series[i].ac / series[i - LOOKBACK].ac - 1

        bench = change(BENCHMARK_CODE)
        for code in codes:
            others = peers[code]
            relative = median(map(change, others)) - bench if len(others) >= MIN_PEERS else None
            events.append(dict(date=rec.date, code=code, peers=others, relative=relative))
    return events


def alternatives(record, scores, trial=None):
    """比較可能な枠だけを入れ替える。くじでも同じ枠数と日別の残数を守る。"""
    eligible = [p for p in record.picks if scores[p.code] is not None]
    keep = {p.code for p in eligible if scores[p.code] > ROUNDING}
    if trial is None:
        order = sorted(eligible, key=lambda p: (-scores[p.code], p.code))
    else:
        order = shuffled(replace(record, picks=eligible), trial).picks
        keep = {p.code for p in order[:len(keep)]}
    slots = iter(order)
    ranked = [p if scores[p.code] is None else next(slots) for p in record.picks]
    gated = [p for p in record.picks if scores[p.code] is None or p.code in keep]
    return replace(record, picks=ranked), replace(record, picks=gated)


def compare(data, days, records, events, paths, payments=None):
    if type(paths) is not int or paths < 1 or [r.date for r in records] != days:
        raise ValueError("経路数または営業日が不正です")
    scores = {}
    for e in events:
        scores.setdefault(e["date"], {})[e["code"]] = e["relative"]
    active = [i for i, rec in enumerate(records) if rec.picks]

    def variants(trial=None):
        rank, gate = records.copy(), records.copy()
        for i in active:
            rank[i], gate[i] = alternatives(records[i], scores[days[i]], trial)
        return rank, gate

    rank, gate = variants()
    reverted = {i: [] for i in active if rank[i].picks != records[i].picks}
    available = {code: set(days) for code in data}
    samples = {k: [] for k in ("base", "rank", "gate", "random_rank", "random_gate")}
    held = set()
    for trial in range(paths):
        order = intraday_path(trial)
        random_rank, random_gate = variants(trial)
        cache = {}

        def replay(rows):
            key = tuple(tuple(p.code for p in rows[i].picks) for i in active)
            if key not in cache:
                acct = checked_account(data, rows, order, days, available, payments)
                cache[key] = acct
                held.update(t.code for t in acct.trades if t.result.filled)
            return cache[key]

        for name, rows in (("base", records), ("rank", rank), ("gate", gate),
                           ("random_rank", random_rank), ("random_gate", random_gate)):
            account = replay(rows)
            orders, fills = decisions(account)
            if name == "base":
                base_orders, base_fills = orders, fills
            if name == "rank":
                rank_orders = orders
            changes = sum(rows[i].picks != records[i].picks for i in active)
            samples[name].append(dict(trial=trial, **metrics(account, changes),
                                      order_days=changed_days(base_orders, orders),
                                      fill_days=changed_days(base_fills, fills)))
        for name, selected, blind in (("rank", rank, random_rank), ("gate", gate, random_gate)):
            samples[name][-1]["vs_random_days"] = sum(selected[i].picks != blind[i].picks for i in active)
        for i, results in reverted.items():
            # 優先順を戻す直前の口座は同一。注文を一件も受けられなければ結果も同一。
            rows = rank.copy()
            if days[i] in rank_orders:
                rows[i] = records[i]
            results.append(dict(trial=trial, **metrics(replay(rows), len(reverted) - 1)))
    accounts = summarize(samples, contrast)
    for name, rows in samples.items():
        if name != "base":
            accounts[name].update(order_days=median(r["order_days"] for r in rows),
                                  fill_days=median(r["fill_days"] for r in rows))
    for name in ("rank", "gate"):
        relative = [dict(r, changed=r["vs_random_days"]) for r in samples[name]]
        accounts[name]["vs_random"] = contrast(samples["random_" + name], relative)
        accounts[name]["vs_random_days"] = median(r["changed"] for r in relative)
    sensitivity = [dict(date=days[i], before=[p.code for p in records[i].picks],
                        after=[p.code for p in rank[i].picks],
                        remaining=contrast(samples["base"], rows), effect=contrast(rows, samples["rank"]))
                   for i, rows in reverted.items()]
    return dict(accounts=accounts, held=sorted(held), rank_reversions=sensitivity,
                samples_digest=digest([samples, reverted]))


def experiment(market, start, end, *, mapping, paths=PATHS, cash=None):
    data, days, stamp = prepare(market, start, end)
    groups = sectors(mapping, start, data)
    records = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    events = signals(data, records, groups)
    payments = verified(cash, days, set(data)) if cash is not None else None
    bench = [b for b in data[BENCHMARK_CODE] if b.date >= start]
    benchmark = (benchmark_income(bench, payments, cash)[0] if payments is not None
                 else bench[-1].ac / bench[0].ac - 1)
    return dict(date=end, start=start, data=stamp, stage="retrospective", model_calls=0,
                paths=paths, seed=SEED, path_method="sha256-code-day-v1", bps=COSTS.slippage_bps,
                benchmark=benchmark, payouts=digest(cash) if payments is not None else None,
                mapping=digest(mapping), available_by=mapping["available_by"], lookback=LOOKBACK,
                min_peers=MIN_PEERS, signals=events, eligible=sum(e["relative"] is not None for e in events),
                removed=sum(e["relative"] is not None and e["relative"] <= ROUNDING for e in events),
                **compare(data, days, records, events, paths, payments))


def demo(market, start, end):
    codes = sorted(set(market) - {BENCHMARK_CODE})
    groups = {c: dict(page=1, sector=f"架空{i//4}") for i, c in enumerate(codes)}
    mapping = dict(as_of="2023-12-31", available_by="2024-01-31",
                   source="https://example.org/demo", classifications=groups)
    return experiment(market, start, end, mapping=mapping)


def main(argv=None):
    parser = source_parser(__doc__)
    parser.add_argument("--sectors", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--dividends", type=Path)
    args = parser.parse_args(argv)
    if args.demo:
        if args.dividends or args.sectors or args.source:
            parser.error("デモに外部資料を付けられません")
        fn = demo
    else:
        if not args.sectors or not args.source:
            parser.error("--sectors と --source が必要です")
        try:
            mapping = load_map(args.sectors, args.source)
            cash = dividends.load_payments(args.dividends) if args.dividends else None
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        fn = partial(experiment, mapping=mapping, cash=cash)
    result = execute(fn, parser, args)
    print("事後試算", result["start"], result["date"], "配当込み" if args.dividends else "価格のみ")
    print("候補", len(result["signals"]), "比較可能", result["eligible"], "見送り案の除外", result["removed"])
    print("保有のあった銘柄", " ".join(result["held"]))
    for name, row in result["accounts"].items():
        value = "保留" if row["profit"] is None else f'{row["profit"]:+,.2f}円'
        print(name, value, "変更日数", row["days_changed"])
        for key, title in (("comparison", "元との差"), ("vs_random", "無作為との差")):
            if "delta" in row.get(key, {}):
                print(title, f'{row[key]["delta"]:+,.2f}円')


if __name__ == "__main__":
    main()
