"""全論点の質問のみと応答追加の追跡先を、同じ月・同じ期間で照合する。"""
from __future__ import annotations

import argparse
from collections import Counter
import math
from statistics import fmean

from swing.forward import digest
import team_deliberation as trial
import team_exchange as ex
import team_history as history
import team_monthly_check as check
import team_monthly_comparison as comparison
import team_monthly_filing_trial as filing
import team_monthly_filings as filings
from team_monthly_score import signs
from team_prices import aggregate
from team_session import fixed

PAIRS = dict(primary=("questions", "dialogue"), again=("questions_again", "dialogue_again"),
             reverse=("questions_reverse", "dialogue_reverse"), repeat=("original", "repeat"),
             timing=("repeat", "timing"), questions=("timing", "questions"),
             overall=("original", "dialogue"), single=("single", "dialogue"),
             control_repeat=("questions", "questions_again"), dialogue_repeat=("dialogue", "dialogue_again"))
BASES = ("all", "etf", "single", "original")
SCOPES = ("full", "new_dates")
PRIMARY = "5"


def selections(item, labels):
    if item["state"] != "complete" or not item["compared"]:
        return {}
    if (set(item["rows"]) != set(labels) or set(item["turns"]) != {"original", *trial.ARMS}
            or not any(r["issues"] for r in item["rows"].values())):
        raise ValueError("当初の候補、論点または比較の回が一致しません")
    selected = {}
    for name, step in item["turns"].items():
        if (step["priority"] != ex.SKIP or set(step["rows"]) != set(labels)
                or any(r["評価"] not in ex.APPRAISE for r in step["rows"].values())):
            raise ValueError("過去の全社の回答を照合できません")
        selected[name] = sorted(k for k, r in step["rows"].items() if r["評価"] == ex.APPRAISE[0])
    return selected


def match(row, item, labels):
    chosen = selections(item, labels)
    companies, benchmark = row["companies"], row["benchmark_pct"]
    all_stocks = row["groups"]["all"]
    if set(companies) != set(labels) or set(all_stocks["members"]) != set(labels):
        raise ValueError("当初の価格と再検討の銘柄に差があります")
    if not labels:
        return dict(status="no_candidates")
    if item["state"] != "complete":
        return dict(status="incomplete")
    if not chosen:
        return dict(status="no_dialogue")
    if (all_stocks["status"] != "measured" or benchmark is None or not math.isfinite(benchmark)
            or any(x is None or not math.isfinite(x) for x in companies.values())):
        return dict(status="missing")
    groups = {a: aggregate(keys, companies, benchmark) for a, keys in chosen.items()}
    if (sorted(row["groups"]["filing_lead"]["members"]) != chosen["original"]
            or groups["original"]["status"] != row["groups"]["filing_lead"]["status"]
            or row["groups"]["filing_single"]["status"] not in ("no_selection", "measured")):
        raise ValueError("当初の統括と単独の追跡先を復元できません")
    groups.update(single=row["groups"]["filing_single"], all=all_stocks)
    for g in groups.values():
        expected = aggregate(g["members"], companies, benchmark)
        if (g["status"] != expected["status"] or g.get("pct") != expected.get("pct")
                or len(set(g["members"])) != len(g["members"])):
            raise ValueError("追跡先と平均の不一致です")
    return dict(status="ready", first=row["first"], last=row["last"], companies=companies,
                groups=groups, benchmark=benchmark)


def point(item, a, b):
    groups = item["groups"]
    x, y = [set(groups[key]["members"]) for key in (a, b)]
    values = {key: g.get("pct") for key, g in groups.items()}
    values["etf"] = item["benchmark"]
    diff = (values[b] or 0)-(values[a] or 0)
    return dict(added=sorted(y-x), removed=sorted(x-y), cash=not x or not y, difference=diff,
                values={name: values[name] for name in dict.fromkeys([a, b, *BASES])})


def compare(points, *, use_cash):
    rows = {day: row for day, row in points.items() if use_cash or not row["cash"]}
    if not rows:
        return dict(days=0, dates=[])
    diffs = [r["difference"] for r in rows.values()]
    keys = next(iter(rows.values()))["values"]
    means = {}
    for key in keys:
        values = [r["values"][key] for r in rows.values()]
        means[key] = fmean(x or 0 for x in values) if use_cash or None not in values else None
    omitted = None
    if len(rows) > 1:
        remaining = [fmean(v["difference"] for d, v in rows.items() if d != leave) for leave in rows]
        omitted = [min(remaining), max(remaining)]
    return dict(days=len(rows), dates=list(rows), means=means, mean=fmean(diffs), signs=signs(diffs),
                changed=sum(bool(v["added"] or v["removed"]) for v in rows.values()),
                added=sum(len(v["added"]) for v in rows.values()),
                removed=sum(len(v["removed"]) for v in rows.values()), omit_one=omitted)


def summarize(daily, dates):
    good = {d: daily[d] for d in dates if d in daily and daily[d]["status"] == "ready"}
    skipped = {d: daily[d]["status"] if d in daily else "not_due" for d in dates if d not in good}
    cases = {}
    for name, (a, b) in PAIRS.items():
        points = {d: point(r, a, b) for d, r in good.items()}
        cases[name] = dict(measured=compare(points, use_cash=False), with_cash=compare(points, use_cash=True),
                           no_selection=[d for d, r in points.items() if r["cash"]])
    return dict(dates=list(good), excluded=skipped, pairs=cases)


def decision_changes(items, dates):
    counts = Counter()
    by_day = {}
    for day in dates:
        trial_day = items[day]
        if trial_day["state"] != "complete" or not trial_day["compared"]:
            continue
        cases = by_day[day] = {}
        for k, row in trial_day["rows"].items():
            control, debate = [[trial_day["turns"][m]["rows"][k]["評価"] for m in arms]
                               for arms in (trial.CONTROL, trial.TREATMENT)]
            a, b = [[v == ex.APPRAISE[0] for v in values] for values in (control, debate)]
            # 「慎重」と「判断保留」は区別して記録し、追跡の有無は別に見る。
            stable = len(set(a)) == len(set(b)) == 1
            change = "same" if a[0] == b[0] else "added" if b[0] else "removed"
            active = bool(row["issues"])
            cases[k] = dict(control=control, debate=debate, active=active, change=change,
                            stable_tracking=stable, stable_rating=row["評価"]["stable_change"])
            counts["companies"] += 1
            counts["direct" if active else "others"] += 1
            if control[0] != debate[0]:
                counts["ratings"] += 1
                counts["rating_only"] += change == "same"
            if change != "same":
                counts[change] += 1
                counts["stable_"+change] += stable
                counts["direct_changed"] += active
            if not stable:
                counts["unstable_tracking"] += 1
    return dict(counts=dict(counts), daily=by_day)


def analyze(source, trials, prices):
    days = sorted(source["packets"])
    if (prices["date"] != source["date"] or sorted(trials) != days
            or not set(source["overlap"]) <= set(days) or source["overlap"] != prices["overlap"]
            or any(x["state"] not in ("complete", "not_applicable") for x in trials.values())):
        raise ValueError("入力・当初の価格と全論点の比較がそろっていません")
    groups = dict(full=days, new_dates=[d for d in days if d not in source["overlap"]])
    horizons = {}
    for period in history.PERIODS:
        h = str(period)
        block = prices["horizons"][h]
        daily, pending = {}, {}
        for day in days:
            start = source["calendar"].index(day)+1
            sessions = source["calendar"][start:start+period]
            if len(sessions) < period:
                pending[day] = len(sessions)
                continue
            row = block["daily"][day]
            if row["date"] != day or row["first"] != sessions[0] or row["last"] != sessions[-1]:
                raise ValueError("比較の起点・終点に差があります")
            daily[day] = match(row, trials[day], source["packets"][day]["rows"])
        if set(block["daily"]) != set(daily) or pending != block["not_due"]:
            raise ValueError("確認できる期間に違いがあります")
        stats = {scope: summarize(daily, dates) for scope, dates in groups.items()}
        horizons[h] = dict(daily=daily, not_due=pending, results=stats)
    changes = {scope: decision_changes(trials, dates) for scope, dates in groups.items()}
    data = dict(date=source["date"], version=1, source=digest(source), trials=digest(trials), changes=changes,
                prices=digest(prices), horizons=horizons, overlap=source["overlap"], primary=PRIMARY,
                questions=trial.summary(trials), counts=dict(Counter(
                    row["actor"] for item in trials.values() for row in item.get("logs", []))),
                orders=False, new_models=0)
    return dict(data, checksum=digest(data))


def evaluate(ref, inputs, *, save=False):
    packets, settings, info = trial.archive(ref)
    source = inputs[0]
    if info["history"] != digest(source):
        raise ValueError("当初の入力を照合できません")
    root = ref.folder / "publications" / "reconsider" / ref.anchor
    results, n = trial.conduct(root, packets, settings)
    if n or set(results) != set(packets) or any(v["state"] == "held" for v in results.values()):
        raise ValueError("全対象日の統括の記録を確認してください")
    prices, original = comparison.evaluate(ref, inputs)
    market = check.raw_prices(ref.folder, source)
    check.verify(source, ref.reports, market, prices, extra=original)
    report = analyze(source, results, prices)
    fixed(root / "prices", ref.anchor, report, save)
    return report, market, results, prices


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    filings.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    report, *_ = evaluate(*filing.load(args), save=args.save)
    print("全論点の質問と応答の差", report["questions"])
    for h, data in report["horizons"].items():
        for scope, batch in data["results"].items():
            print(h, "営業日", scope, "比較外", dict(Counter(batch["excluded"].values())))
            for key in ("primary", "again", "reverse"):
                group = batch["pairs"][key]
                print(key, "両方で追跡", group["measured"]["days"], "平均差", group["measured"].get("mean"),
                      "現金待機も含む平均差", group["with_cash"].get("mean"))
    print("過去の月初の事後研究。追加のモデル依頼・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
