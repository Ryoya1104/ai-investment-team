"""日足と決算の2条件で同じ会社を追跡したか、4群がそろった日の価格差を比較する。"""
from __future__ import annotations

import argparse
from collections import Counter
from statistics import fmean

from earnings_study import read
from swing.forward import digest
from swing.record_store import save_once
import team_history as history
import team_history_score as chart
import team_history_trial as trial
import team_monthly_filing_trial as study
import team_monthly_filings as filings
import team_monthly_quality as quality
import team_monthly_score as prices
import team_prices

FOUR = ("chart_single", "chart_lead", "filing_single", "filing_lead")
MEASURES = (*FOUR, "all", "etf", "chart_gap", "filing_gap", "single_shift", "lead_shift", "gap_shift")


def changes(before, after):
    if before["state"] != "complete" or after["state"] != "complete":
        return {}
    old = before["initial"]["rows"]
    latest = after["initial"]["rows"]
    if set(old) != set(latest):
        raise ValueError("両試験の会社が異なります")
    return {k: {role: dict(before=row[role], after=latest[k][role],
                           changed=row[role]["評価"] != latest[k][role]["評価"],
                           reason_changed=row[role]["根拠"] != latest[k][role]["根拠"],
                           added=row[role]["評価"] != "追跡" and latest[k][role]["評価"] == "追跡",
                           removed=row[role]["評価"] == "追跡" and latest[k][role]["評価"] != "追跡")
                for role in ("単独", "統括")} for k, row in old.items()}


def company_stats(daily, packets):
    pairs = [item for d, r in daily.items() for item in r["changes"].values()]
    subjects = [v for d in daily for v in packets[d]["rows"].values()]
    current = [v["research"] for v in subjects]
    changes = {role: {k: sum(c[role][k] for c in pairs)
                      for k in ("changed", "reason_changed", "added", "removed")} for role in ("単独", "統括")}
    return dict(cases=len(subjects), companies=len({v["code"] for v in subjects}), matched=len(pairs),
                days=len(daily), complete=sum(bool(v["changes"]) for v in daily.values()), changes=changes,
                financial=sum("fundamental" not in r["missing"] for r in current),
                recent=sum("news" not in r["missing"] for r in current),
                notes=sum("F5" in r["signals"] for r in current),
                reasons=dict(Counter(v["reason"] or "prepared" for d in daily for v in packets[d]["evidence"].values())))


def match(row, record):
    groups = {"all": row["groups"]["all"], "chart_single": row["groups"]["single"],
              "chart_lead": row["groups"]["lead"]}
    labels = row["companies"]
    selected, unavailable = chart.selections(record, labels)
    for key in ("single", "lead"):
        groups["filing_"+key] = (dict(status=unavailable[key], members=[], absent=[]) if key in unavailable
                                 else team_prices.aggregate(selected[key], labels, row["benchmark_pct"]))
    result = dict(date=row["date"], first=row["first"], last=row["last"], groups=groups,
                  benchmark_pct=row["benchmark_pct"], companies=labels)
    if not all(g["status"] == "measured" for g in groups.values()):
        return dict(result, status="unmeasured")
    a, b, c, d = (groups[key]["pct"] for key in FOUR)
    values = dict(chart_single=a, chart_lead=b, filing_single=c, filing_lead=d,
                  all=groups["all"]["pct"], etf=row["benchmark_pct"],
                  chart_gap=b-a, filing_gap=d-c, single_shift=c-a, lead_shift=d-b, gap_shift=(d-c)-(b-a))
    return dict(result, status="measured", values=values)


def compare(rows, days):
    valid = {d: rows[d]["values"] for d in days if d in rows and rows[d]["status"] == "measured"}
    skipped = {d: {k: g["status"] for k, g in rows[d]["groups"].items() if g["status"] != "measured"}
               for d in days if d in rows and d not in valid}
    out = dict(days=len(valid), dates=list(valid), skipped=skipped, pending=[d for d in days if d not in rows])
    if not valid:
        return out
    values = {k: [r[k] for r in valid.values()] for k in MEASURES}
    means = {k: fmean(v) for k, v in values.items()}
    directions = {k: prices.signs(v) for k, v in values.items()}
    omit = {}
    if len(valid) > 1:
        for key in ("chart_gap", "filing_gap", "lead_shift", "single_shift", "gap_shift"):
            remaining = [fmean(v[key] for d, v in valid.items() if d != leave) for leave in valid]
            omit[key] = dict(low=min(remaining), high=max(remaining))
    return dict(out, means=means, directions=directions, excluding_one=omit)


def summarize(source, new, old_prices, before, after):
    packets = new["packets"]
    if (new["history"] != digest(source) or old_prices["source"] != digest(source)
            or old_prices["trials"] != digest(before)
            or any(set(r) != set(packets) for r in (before, after, source["packets"]))):
        raise ValueError("比較する日付・日足版の記録が異なります")
    checks = {d: dict(before=before[d]["state"], after=after[d]["state"],
                      changes=changes(before[d], after[d])) for d in packets}
    targets = dict(full=sorted(packets), new_dates=sorted(set(packets)-set(source["overlap"])))
    groups = {k: company_stats({d: checks[d] for d in days}, packets) for k, days in targets.items()}
    horizons = {}
    for h in history.PERIODS:
        record = old_prices["horizons"][str(h)]
        if (set(record["daily"]) & set(record["not_due"]) or
                (set(record["daily"]) | set(record["not_due"])) != set(packets)):
            raise ValueError("比較期間と対象日が一致しません")
        rows = {d: match(r, after[d]) for d, r in record["daily"].items()}
        summaries = {key: compare(rows, days) for key, days in targets.items()}
        horizons[str(h)] = dict(daily=rows, not_due=record["not_due"], comparisons=summaries)
    own = trial.counts(after)
    reused = trial.counts({d: {"logs": r["reused"]} for d, r in after.items()})
    report = quality.audit(new, after)
    result = dict(date=source["date"], version=1, chart=digest(old_prices), source=digest(new),
                  answers=digest(after), counts=own, reused=reused, checks=checks, summary=groups,
                  quality=report, horizons=horizons, overlap=source["overlap"])
    return dict(result, checksum=digest(result))


def evaluate(ref, inputs, *, save=False):
    after = ref.verified()
    old, before = prices.evaluate(ref.folder, inputs)
    result = summarize(inputs[0], ref.enriched, old, before, after)
    path = ref.folder / "publications" / "comparisons" / (ref.anchor + ".json")
    if save:
        save_once(path.parent, ref.anchor, result, indent=2)
    if not path.exists() or digest(read(path)) != digest(result):
        raise ValueError("価格比較が未保存か再計算が一致しません")
    return result, after


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    filings.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    ref, inputs = study.load(args)
    data, _ = evaluate(ref, inputs, save=args.save)
    print("追加", data["counts"], "再利用", data["reused"])
    for key, group in data["summary"].items():
        print(key, group)
        for h, period in data["horizons"].items():
            comp = period["comparisons"][key]
            print(h, "営業日目", comp["days"], "日", {k: round(v, 3) for k, v in comp.get("means", {}).items()})
    print("共通日の日別平均。後で取得した資料を含み、当時の判断・取引利益ではありません。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
