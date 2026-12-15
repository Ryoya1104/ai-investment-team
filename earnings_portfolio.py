"""固定した決算候補を、価格候補と同じ資金・保有上限で比較する。"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
from statistics import median

import earnings_audit
from dividend_replay import benchmark_income, verified
from earnings_window import delayed_orders, selections, verified_inputs
from pullback_study import combine, fills
from swing import dividends
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, checked_account, portfolios
from swing.forward import COSTS, PATHS, digest, fingerprints
from swing.loss_study import market_gate
from swing.record_store import save_once
from weekly_review import history, prepare
from weekly_trials import SEED, intraday_path, metrics, summarize

PRIMARY = "positive"


def collect(folders, root, days, stamp):
    groups = {}
    releases, periods, documents = set(), set(), []
    for folder in folders:
        locked, report, data, values, changes, sources = verified_inputs(folder, root)
        if (any(not bars or bars[-1].date != days[-1] for bars in data.values())
                or digest(fingerprints(data, days[-1])) != stamp):
            raise ValueError("決算ごとの価格履歴・最終日が一致しません")
        for row in locked["batch"]["events"]:
            key = row["code"], row["release"]
            period = row["code"], row["period_end"]
            if key in releases or period in periods:
                raise ValueError("決算の公表日または対象期末が重複しています")
            if row["release"] not in days:
                raise ValueError("対象期間に含まれない公表日があります")
            releases.add(key)
            periods.add(period)
        documents.append(dict(inputs=locked["fingerprint"], **sources))
        for name, rows in selections(report, values, changes).items():
            groups.setdefault(name, []).extend(rows)
    if not documents:
        raise ValueError("固定した決算入力が必要です")
    return groups, sorted(documents, key=lambda d: d["inputs"]), len(releases)


def variants(data, days, base, groups):
    schedules = {}
    for name, selected in groups.items():
        items = [dict(r, numeric=True) for r in selected]
        raw, rejected = earnings_audit.orders(data, items, days, False)
        k = sum(len(r.picks) for r in raw)
        for gated in (True, False):
            proposed = market_gate(data[BENCHMARK_CODE], raw) if gated else raw
            records, extra, overlap = combine(base, proposed)
            for old, new in zip(base, proposed, strict=True):
                picks = {p.code: p for p in old.picks}
                if any(p.code in picks and picks[p.code] != p for p in new.picks):
                    raise ValueError("重複した候補の注文条件に差があります")
            blocked = k - sum(len(r.picks) for r in proposed)
            if len(items) != sum(rejected.values()) + blocked + overlap + len(extra):
                raise ValueError("決算候補数と採否が一致しません")
            details = dict(selected=len(items), sizing=sum(rejected.values()), blocked=blocked,
                           overlap=overlap, added=len(extra))
            key = name if gated else name + "_ungated"
            schedules[key] = records, extra, details
    return schedules


def simulate(data, days, base, groups, paths, payments=None):
    if type(paths) is not int or paths < 1 or not days or [r.date for r in base] != days:
        raise ValueError("比較経路数または対象日が不正です")
    schedules = variants(data, days, base, groups)
    main, added, _ = schedules[PRIMARY]
    omitted = {}
    for code in sorted({c for d, c in added}):
        # 当該会社の決算による追加だけを外す。価格による候補は残す。
        included = {(d, c) for d, c in added if c != code}
        removed = added - included
        rows = [replace(r, picks=[p for p in r.picks if (r.date, p.code) not in removed]) for r in main]
        omitted[code] = rows, included
    available = {c: set(days) for c in data}
    samples = {key: [] for key in ["base", *schedules]}
    exclusion = {c: [] for c in omitted}
    counters = {k: {p: Counter() for p in sorted(v[1])} for k, v in schedules.items()}
    held = set()
    for trial in range(paths):
        order = intraday_path(trial)
        cache = {}

        def replay(records, extra):
            # 全案で同じ注文票と優先順。追加の日・銘柄が同じなら同一経路内で口座を共有できる。
            key = frozenset(extra)
            if key not in cache:
                acct = checked_account(data, records, order, days, available, payments)
                if any(t.result.reason == "split" for t in acct.trades):
                    raise ValueError("分割による中止・評価打ち切りを確認してください")
                cache[key] = acct
                held.update(c for _, c in fills(acct))
            return cache[key]

        baseline = replay(base, set())
        samples["base"].append(dict(trial=trial, **metrics(baseline, 0)))
        prior = fills(baseline)
        for name, (records, extra, _) in schedules.items():
            account = replay(records, extra)
            for key, status in delayed_orders(account, extra).items():
                counters[name][key][status] += 1
            current = fills(account)
            samples[name].append(dict(trial=trial, **metrics(account, len({d for d, c in extra})),
                                      added=len(current & extra), lost=len(prior - current),
                                      gained=len(current - prior - extra)))
        for code, (records, extra) in omitted.items():
            exclusion[code].append(dict(trial=trial, **metrics(replay(records, extra), len({d for d, c in extra}))))
    accounts = summarize(samples)
    for name, (_, _, details) in schedules.items():
        changes = {k: median(r[k] for r in samples[name]) for k in ("added", "lost", "gained")}
        outcomes = [dict(date=d, code=c, counts=dict(counts)) for (d, c), counts in counters[name].items()]
        accounts[name].update(selection=details, fill_changes=changes, outcomes=outcomes)
    remaining = summarize({"base": samples["base"], **exclusion})
    return dict(accounts=accounts, held=sorted(held), without_issuer={c: remaining[c] for c in exclusion},
                samples_digest=digest([samples, exclusion]))


def experiment(market, start, end, *, folders, root, paths=PATHS, cash=None):
    data, days, stamp = prepare(market, start, end)
    groups, documents, count = collect(folders, root, days, stamp)
    base = market_gate(data[BENCHMARK_CODE], portfolios(data, days)[WIDTH])
    payments = verified(cash, days, set(data)) if cash is not None else None
    bench = [b for b in data[BENCHMARK_CODE] if b.date >= start]
    benchmark = (benchmark_income(bench, payments, cash)[0] if payments is not None
                 else bench[-1].ac / bench[0].ac - 1)
    return dict(date=end, start=start, data=stamp, stage="retrospective", model_calls=0,
                paths=paths, seed=SEED, path_method="sha256-code-day-v1", costs=asdict(COSTS),
                primary=PRIMARY, benchmark=benchmark, payouts=digest(cash) if payments is not None else None,
                disclosures=count, inputs=documents, **simulate(data, days, base, groups, paths, payments))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--earnings", type=Path, action="append", required=True)
    for arg in ("root", "out"):
        parser.add_argument("--" + arg, type=Path, required=True)
    for arg in ("start", "end"):
        parser.add_argument("--" + arg, required=True)
    parser.add_argument("--dividends", type=Path)
    args = parser.parse_args(argv)
    try:
        cash = dividends.load_payments(args.dividends) if args.dividends else None
        result = experiment(history(args.root), args.start, args.end, folders=args.earnings, root=args.root, cash=cash)
        print(save_once(args.out, args.end, result, indent=2))
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))
    print("事後試算", result["disclosures"], "件", "配当込み" if cash is not None else "価格のみ")
    for name, item in result["accounts"].items():
        value = "保留" if item["profit"] is None else f'{item["profit"]:+,.2f}円'
        gap = item.get("comparison", {}).get("delta")
        print(name, value, "" if gap is None else f'差 {gap:+,.2f}円', item.get("selection", ""))
    print("保有あり", " ".join(result["held"]))


if __name__ == "__main__":
    main()
