"""復元した日足の研究で、全日分の回答を確定した後にだけ価格の推移を集計する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from pathlib import Path
from statistics import fmean

from earnings_study import read
import light_day
from light_windows import root_dir
from swing.forward import digest
from swing.record_store import save_once
import team_history as history
import team_history_trial as trials
from team_inputs import private_folder
import team_prices
import team_synthesis

PAIRS = {
    "initial": ("single", "lead"),
    "A": ("original_facts", "original_debate"),
    "A_reverse": ("original_facts_reversed", "original_debate_reversed"),
    "B": ("peer_facts", "peer_debate"),
    "B_reverse": ("peer_facts_reversed", "peer_debate_reversed"),
}


def histories(root, source, *, lookback=False):
    days, hashes, sha = history.verified(root, source["date"])
    if days != source["calendar"] or sha != source["audit_sha"]:
        raise ValueError("登録時の日足と照合資料が異なります")
    first = min(source["packets"])
    wanted = {row["code"] for item in source["packets"].values() for row in item["rows"].values()}
    etf = light_day.BENCHMARK_CODE
    wanted.add(etf)
    local = {}
    for d in days[0 if lookback else days.index(first):]:
        listing, _, quotes = history.one_day(root, d, hashes[d])
        local[d] = {c: light_day.checked_bar(quotes[c]) for c in wanted if c in quotes and c in listing}
    return local


def series_return(prices, code, day, sessions):
    observed = [prices[d].get(code) for d in [day, *sessions]]
    if any(b is None for b in observed):
        return None
    return team_prices.change(observed, code, day, sessions)


def selections(record, labels):
    mode = record["state"]
    target = {"all": list(labels)}
    missing = {}
    if mode == "complete":
        own = record["initial"]["rows"]
        if set(labels) != set(own):
            raise ValueError("元の候補とモデルの評価対象が異なります")
        for key, role in (("single", "単独"), ("lead", "統括")):
            target[key] = [k for k, row in own.items() if row[role]["評価"] == "追跡"]
        trial = record["test"]
        if trial["state"] == "complete":
            for actor in team_synthesis.MODELS:
                rows = trial["rows"][actor]
                if set(rows) != set(trial["topics"]) or not rows.keys() <= own.keys():
                    raise ValueError("観測だけと対話追加で、別の会社を見ています")
                for i, test in enumerate(team_synthesis.TESTS):
                    target[f"{actor}_{test}"] = [k for k, row in rows.items()
                                                 if row["仮説"]["values"][i] == "支持を維持"]
        elif trial["state"] != "not_applicable":
            raise ValueError("対話の比較が未完了です")
    elif mode not in ("no_candidates", "held"):
        raise ValueError("未確定の試験が残っています")
    for left, right in PAIRS.values():
        for key in (left, right):
            if key not in target:
                missing[key] = {"complete": "no_topics", "no_candidates": "no_candidates",
                                "held": "unanswered"}[mode]
    return target, missing


def score(day, horizon, source, results, prices):
    if horizon not in history.PERIODS:
        raise ValueError("未登録の期間です")
    calendar = source["calendar"]
    first = calendar.index(day) + 1
    days = calendar[first:first+horizon]
    if len(days) != horizon:
        raise ValueError("比較する営業日が不足しています")
    etf = series_return(prices, light_day.BENCHMARK_CODE, day, days)
    if etf is None:
        raise ValueError("比較対象の日足が不足しています")
    rows = source["packets"][day]["rows"]
    returns = {k: series_return(prices, v["code"], day, days) for k, v in rows.items()}
    selected, unscored = selections(results[day], rows)
    baskets = {k: team_prices.aggregate(labels, returns, etf) for k, labels in selected.items()}
    if not rows:
        baskets["all"]["status"] = "no_candidates"
    for k, reason in unscored.items():
        baskets[k] = dict(status=reason, members=[], absent=[])
    return dict(date=day, first=days[0], last=days[-1], horizon=horizon, benchmark_pct=etf,
                companies=returns, groups=baskets)


def paired(rows, left, right):
    valid, skipped = {}, {}
    for day, row in rows.items():
        a, b, all_items = (row["groups"][k] for k in (left, right, "all"))
        statuses = [x["status"] for x in (a, b, all_items)]
        if any(s != "measured" for s in statuses):
            skipped[day] = statuses
            continue
        before, after = set(a["members"]), set(b["members"])
        valid[day] = dict(before=a["pct"], after=b["pct"], delta=b["pct"]-a["pct"],
                          all_pct=all_items["pct"], etf=row["benchmark_pct"],
                          before_count=len(before), after_count=len(after),
                          common=len(before & after), changed=before != after,
                          added=sorted(after-before), removed=sorted(before-after))
    result = dict(days=len(valid), paired=valid, skipped=skipped)
    if not valid:
        return result
    mean = {key: fmean(v[key] for v in valid.values()) for key in ("before", "after", "delta", "all_pct", "etf")}
    totals = {key: sum(v[key] for v in valid.values())
              for key in ("before_count", "after_count", "common", "changed")}
    diffs = {f"{field}_{base}_pp": mean[field] - mean[base]
             for base in ("all_pct", "etf") for field in ("before", "after")}
    return dict(result, means=mean, totals=totals, differences=diffs)


def summarize(source, records, market):
    days = history.origins(source["calendar"])
    if set(records) != set(days):
        raise ValueError("全対象日の試行が必要です")
    horizons = {}
    for horizon in history.PERIODS:
        rows = {d: score(d, horizon, source, records, market) for d in days}
        pairs = {k: paired(rows, l, r) for k, (l, r) in PAIRS.items()}
        horizons[str(horizon)] = dict(daily=rows, comparisons=pairs)
    stocks = [v["code"] for item in source["packets"].values() for v in item["rows"].values()]
    return dict(version=1, date=source["date"], source=digest(source), trials=digest(records),
                counts=trials.counts(records), states=dict(Counter(r["state"] for r in records.values())),
                cases=len(stocks), distinct=len(set(stocks)), horizons=horizons)


def evaluate(root, folder, source, *, save=False, observe=None):
    records = {label: trials.verified_results(folder, source, guarded=label == "guarded")
               for label in ("original", "guarded")}
    market = histories(root, source, lookback=observe is not None)
    runs = {k: summarize(source, r, market) for k, r in records.items()}
    data = dict(date=source["date"], runs=runs)
    result = dict(data, checksum=digest(data))
    path = folder / "scores" / (source["date"] + ".json")
    if save:
        save_once(path.parent, source["date"], result, indent=2)
    if not path.exists() or digest(read(path)) != digest(result):
        raise ValueError("確定した集計がないか、再計算が一致しません")
    if observe is not None:
        observe(market, result, records)
    return result, records


def display(result):
    print("過去の日足だけの比較", result["states"], "対象", result["cases"], "実数", result["distinct"])
    for n, record in result["horizons"].items():
        print(n, "営業日目")
        for label, item in record["comparisons"].items():
            if item["days"]:
                metrics = item["means"]
                print(label, item["days"], "日", "構成変化", item["totals"]["changed"],
                      f'前 {metrics["before"]:+.3f}% 後 {metrics["after"]:+.3f}% 差 {metrics["delta"]:+.3f}ポイント')
            else:
                print(label, "比較日なし")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    root, folder = root_dir(), private_folder(args.folder)
    source = history.freeze(root, folder, args.as_of.isoformat())
    series, _ = evaluate(root, folder, source, save=args.save)
    for key, title in (("original", "初回"), ("guarded", "機械保留を加えた補助試験")):
        print(title)
        display(series["runs"][key])
    print("価格騰落の平均。配当・分配・費用を除く。利益や発注の評価には使えません。")


if __name__ == "__main__":
    main()
