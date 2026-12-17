"""追加の注意書きと全論点の応答を分け、4条件で同じ月の価格を照合する。"""
from __future__ import annotations

import argparse
from collections import Counter
from statistics import fmean

from swing.forward import digest
import team_deliberation as trial
import team_deliberation_matrix as matrix
import team_deliberation_score as score
from team_monthly_score import signs
from team_prices import aggregate
from team_session import fixed

REPEATS = dict(zip(("primary", "again", "reverse"), matrix.SUFFIXES, strict=True))
BASES = ("original", "repeat", "timing", "single", "all", "etf")


def windows(data, panels):
    result = {}
    for day, observed in data.items():
        if observed["status"] != "ready":
            continue
        review = panels[day]
        if review["status"] != "compared" or set(observed["companies"]) != set(review["rows"]):
            raise ValueError("価格のある日と統括の再検査が一致しません")
        groups = observed["groups"].copy()
        for method, members in review["chosen"].items():
            calculated = aggregate(members, observed["companies"], observed["benchmark"])
            if method in groups and groups[method] != calculated:
                raise ValueError("当初の統括の追跡先・平均に差があります")
            groups[method] = calculated
        if set(groups) != {*BASES[:-1], *(k+s for k in matrix.CELLS for s in matrix.SUFFIXES)}:
            raise ValueError("統括の比較に不足があります")
        result[day] = dict(observed, groups=groups)
    return result


def point(row, suffix):
    groups = row["groups"]
    values = {k: groups[k+suffix].get("pct") for k in matrix.CELLS}
    waiting = [k for k, v in values.items() if v is None]
    values.update({k: groups[k].get("pct") for k in BASES[:-1]}, etf=row["benchmark"])
    differences, switches = {}, {}
    for name, (a, b) in matrix.EDGES.items():
        differences[name] = (values[b] or 0)-(values[a] or 0)
        x, y = [set(groups[k+suffix]["members"]) for k in (a, b)]
        switches[name] = dict(added=sorted(y-x), removed=sorted(x-y))
    differences["interaction"] = differences["guided"] - differences["plain"]
    return dict(values=values, waiting=waiting, deltas=differences, changes=switches)

def contrast(points, *, cash):
    rows = {d: p for d, p in points.items() if cash or not p["waiting"]}
    if not rows:
        return dict(dates=[], months=0)
    means = {}
    for k in (*matrix.CELLS, *BASES):
        values = [r["values"][k] for r in rows.values()]
        means[k] = fmean(v or 0 for v in values) if cash or None not in values else None
    effects = {}
    for k in (*matrix.EDGES, "interaction"):
        moves = [x["deltas"][k] for x in rows.values()]
        omitted = [fmean(x["deltas"][k] for d, x in rows.items() if d != skip)
                   for skip in rows] if len(rows) > 1 else []
        change = {}
        if k != "interaction":
            cases = [v["changes"][k] for v in rows.values()]
            change = dict(changed=sum(bool(x["added"] or x["removed"]) for x in cases),
                          added=sum(len(x["added"]) for x in cases), removed=sum(len(x["removed"]) for x in cases))
        effects[k] = dict(mean=fmean(moves), signs=signs(moves), **change,
                          omit_one=[min(omitted), max(omitted)] if omitted else None)
    return dict(dates=list(rows), months=len(rows), means=means, effects=effects)


def analyze(prices, panels):
    if prices["date"] != panels["date"] or prices["trials"] != panels["prior"]:
        raise ValueError("統括の当初の比較と価格が一致しません")
    horizons = {}
    for n, original in prices["horizons"].items():
        days = windows(original["daily"], panels["observations"])
        runs = {}
        for key, suffix in REPEATS.items():
            rows = {day: point(row, suffix) for day, row in days.items()}
            metrics = {}
            for scope, info in original["results"].items():
                dates = info["dates"]
                if (sorted(set(dates) | set(info["excluded"])) != panels["scopes"][scope]["dates"]
                        or sorted(d for d in days if scope == "full" or d not in prices["overlap"]) != dates):
                    raise ValueError("対象の月が当初と異なります")
                series = {d: rows[d] for d in dates}
                metrics[scope] = dict(excluded=info["excluded"], waiting={d: r["waiting"] for d, r in series.items()
                                                                       if r["waiting"]},
                                      measured=contrast(series, cash=False), with_cash=contrast(series, cash=True))
            runs[key] = dict(daily=rows, results=metrics)
        horizons[n] = runs
    data = dict(date=prices["date"], version=1, prices=digest(prices), matrix=digest(panels),
                horizons=horizons, primary=score.PRIMARY, orders=False, new_models=0)
    return dict(data, checksum=digest(data))


def evaluate(ref, inputs, *, save=False):
    root = ref.folder / "publications" / "reconsider" / ref.anchor
    packets, settings, source = trial.archive(ref)
    panels, earlier, _ = matrix.evaluate(root, packets, settings, source)
    frozen = inputs[0]
    if digest(frozen) != source["history"]:
        raise ValueError("元の価格の資料と異なります")
    extra, after = score.comparison.evaluate(ref, inputs)
    market = score.check.raw_prices(ref.folder, frozen)
    score.check.verify(frozen, ref.reports, market, extra, extra=after)
    prices = score.analyze(frozen, earlier, extra)
    fixed(root / "prices", ref.anchor, prices, False)
    data = analyze(prices, panels)
    fixed(root / "effects", ref.anchor, data, save)
    return data, panels, prices, extra, market


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    score.filings.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    data, *_ = evaluate(*score.filing.load(args), save=args.save)
    for h, trials in data["horizons"].items():
        for name, trial_result in trials.items():
            group = trial_result["results"]["full"]
            measured = group["measured"]
            print(h, "営業日目", name, "対象", measured["months"], "見送り", len(group["waiting"]),
                  "その他比較外", dict(Counter(group["excluded"].values())))
            if measured["months"]:
                print("ポイント差", {k: round(v["mean"], 4) for k, v in measured["effects"].items()})
    print("過去の価格を照合。追加のAI実行・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
