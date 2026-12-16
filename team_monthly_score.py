"""月初に調べた各群の翌日以降の価格変化。確定した日別試行だけを比較する。"""
from __future__ import annotations

import argparse
from collections import Counter
from statistics import fmean

from earnings_study import read
import light_day
from swing.forward import digest
from swing.record_store import save_once
import team_history as history
import team_history_score as previous
from team_inputs import private_folder
import team_monthly as monthly
import team_monthly_trial as trials


def histories(folder, source, *, lookback=False):
    spec = read(folder / "plan" / (source["date"] + ".json"))
    sha, hashes = monthly.verified(folder, spec)
    if source["audit_sha"] != sha or source["calendar"] != list(hashes) or digest(spec) != source["plan"]:
        raise ValueError("判定時と価格比較時の資料が異なります")
    wanted = {row["code"] for pkt in source["packets"].values() for row in pkt["rows"].values()}
    wanted.add(light_day.BENCHMARK_CODE)
    calendar = source["calendar"]
    market = {}
    start = 0 if lookback else calendar.index(min(source["packets"]))
    for d in calendar[start:]:
        listing, _, quotes = history.one_day(folder / "cache", d, hashes[d])
        market[d] = {k: light_day.checked_bar(quotes[k]) for k in wanted & listing.keys() & quotes.keys()}
    return market


def signs(values):
    return dict(positive=sum(v > 0 for v in values), zero=sum(v == 0 for v in values),
                negative=sum(v < 0 for v in values))


def compare(rows, left, right):
    result = previous.paired(rows, left, right)
    pairs = result["paired"]
    if not pairs:
        return result
    keys = ("before", "after", "all_pct", "etf", "delta")
    result["directions"] = {k: signs([item[k] for item in pairs.values()]) for k in keys}
    if len(pairs) > 1:
        means = {d: fmean(other["delta"] for day, other in pairs.items() if day != d) for d in pairs}
        result["excluding_one"] = dict(low=min(means.values()), high=max(means.values()), means=means)
    return result


def summarize(source, results, market):
    calendar = source["calendar"]
    days = sorted(source["packets"])
    prior = source["overlap"]
    if set(results) != set(days) or not set(prior) <= set(days):
        raise ValueError("対象の試行または重複日を確認できません")
    horizons = {}
    for horizon in history.PERIODS:
        daily, not_due = {}, {}
        for d in days:
            available = len(calendar) - calendar.index(d) - 1
            if available < horizon:
                not_due[d] = available
            else:
                daily[d] = previous.score(d, horizon, source, results, market)
        groups = {"full": daily, "new_dates": {d: v for d, v in daily.items() if d not in prior}}
        comparisons = {s: {k: compare(rows, *pair) for k, pair in previous.PAIRS.items()}
                       for s, rows in groups.items()}
        horizons[str(horizon)] = dict(daily=daily, not_due=not_due, comparisons=comparisons)
    codes = [v["code"] for pkt in source["packets"].values() for v in pkt["rows"].values()]
    own, past = trials.counts(results, prior)
    return dict(date=source["date"], version=1, source=digest(source), trials=digest(results),
                states=dict(Counter(r["state"] for r in results.values())), counts=own, reused=past,
                overlap=prior, cases=len(codes), distinct=len(set(codes)), horizons=horizons)


def evaluate(folder, inputs, *, save=False):
    source = inputs[0]
    results = trials.verified_results(folder, inputs)
    data = summarize(source, results, histories(folder, source))
    return confirm(folder, data, save=save), results


def confirm(folder, data, *, save=False):
    record = dict(data, checksum=digest(data))
    path = folder / "scores" / (data["date"] + ".json")
    if save:
        save_once(path.parent, data["date"], record, indent=2)
    if not path.exists() or digest(read(path)) != digest(record):
        raise ValueError("月初の価格の集計が未保存か、再計算が一致しません")
    return record


def display(data):
    print("延べ", data["cases"], "件、実数", data["distinct"], "社", data["states"])
    print("月初の依頼", data["counts"], "以前の依頼", data["reused"])
    for n, record in data["horizons"].items():
        print(n, "営業日目", "未到来と経過営業日", record["not_due"])
        for key, group in record["comparisons"].items():
            for name, item in group.items():
                if not item["days"]:
                    print(key, name, "比較できる日なし")
                    continue
                m, d = item["means"], item["directions"]
                label = "単独→統括" if name == "initial" else "観測→対話 " + name
                print(key, label, item["days"], "日",
                      f'{m["before"]:+.3f}% → {m["after"]:+.3f}% 差 {m["delta"]:+.3f}ポイント',
                      f'候補全体 {m["all_pct"]:+.3f}% ETF {m["etf"]:+.3f}%',
                      "差の方向", d["delta"])
    print("同日の価格比較。配当・分配・費用なし。実際の利益や注文は扱いません。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trials.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    folder = private_folder(args.folder)
    inputs = trials.load(folder, args.from_month, args.as_of, args.prior)
    data, _ = evaluate(folder, inputs, save=args.save)
    display(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
