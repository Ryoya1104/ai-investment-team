"""決算予定を復元後の優先と、従来の追跡への仮配分を月ごとに同じ日足で照合する。"""
from __future__ import annotations

import argparse
from decimal import Decimal as D, localcontext

from earnings_study import read
from swing.forward import digest
import team_deliberation_cash as old_cash
import team_monthly_cash as cash
import team_monthly_priority as trial
from team_session import fixed

TRACK = {"tracked_single": "single", "tracked_lead": "original", "tracked_dialogue": "dialogue"}
GATED = {k.replace("tracked", "gated"): k for k in TRACK}
PRIORITY = ("single", "lead", *trial.ARMS)
FIRST = ("first_single", "first_lead")
GROUPS = (*PRIORITY, *FIRST, *TRACK, *GATED)
PAIRS = dict(team=("single", "lead"), choice=("first_lead", "lead"), risk=("first_single", "first_lead"),
             primary=("questions", "dialogue"), again=("questions_again", "dialogue_again"),
             reverse=("questions_reverse", "dialogue_reverse"), full=("lead", "dialogue"))
PLAN = dict(capital=cash.CASH, slots=cash.SLOTS, shares=cash.LOT, horizon=cash.HORIZON, costs=list(cash.COSTS),
            order=cash.ORDER[0], priority_count=1, stop=False, per_month=True, tax=False, dividends=False)


def stored(folder, day):
    previous = read(folder/"publications"/"reconsider"/day/"cash"/(day+".json"))
    if (previous.get("checksum") != digest({k: v for k, v in previous.items() if k != "checksum"})
            or previous["date"] != day or previous["primary"] != old_cash.PRIMARY):
        raise ValueError("当初の試算を確認してください")
    return previous


def members(rows, labels):
    if set(rows) != set(labels) or any(r["評価"] not in trial.ex.APPRAISE for r in rows.values()):
        raise ValueError("元の評価が不足しています")
    return sorted(k for k, r in rows.items() if r["評価"] == "追跡")


def selections(day, labels, checks, old, extra, result):
    if (old["state"] != "complete" or extra["state"] != "complete" or not extra["compared"]
            or old["date"] != day or extra["date"] != day or not old["initial"]["complete"]
            or any(old["initial"][k] != trial.ex.SKIP for k in ("single", "lead"))
            or extra["turns"]["dialogue"]["priority"] != trial.ex.SKIP
            or set(checks) != set(labels) or any(checks[k]["code"] != v for k, v in labels.items())):
        raise ValueError("比較に必要な当初の議論と優先を照合できません")
    earlier = old["initial"]["rows"]
    passed = sorted(k for k, v in checks.items() if v["screen"]["status"] == "passed")
    if (result["state"] != ("complete" if passed else "not_applicable")
            or passed and result["date"] != day):
        raise ValueError("仮条件の検査または回答が未確定です")
    groups = dict(tracked_single=members({k: r["単独"] for k, r in earlier.items()}, labels),
                  tracked_lead=members({k: r["統括"] for k, r in earlier.items()}, labels),
                  tracked_dialogue=members(extra["turns"]["dialogue"]["rows"], labels))
    for gated, before in GATED.items():
        groups[gated] = [k for k in groups[before] if k in passed]
    options = result.get("available", dict(single=[], lead=[]))
    for role, eligible in options.items():
        if len(set(eligible)) != len(eligible) or not set(eligible) <= set(passed):
            raise ValueError("仮条件または選択肢に不一致があります")
        groups["first_"+role] = sorted(eligible)[:1]
    if not set(options["lead"]) <= set(options["single"]):
        raise ValueError("統括で選択肢が増えています")
    states = {}
    for arm in PRIORITY:
        state = states[arm] = trial.status(result, arm)
        if state == "no_topics":
            raise ValueError("追加論点の比較ができない日を見送りにできません")
        groups[arm] = [result["turns"][arm]["priority"]] if state == "selected" else []
    return dict(groups=groups, states=states, passed=passed, options=options)


def windows(source, verified, before, added, results, market):
    dates = sorted(source["packets"])
    sessions = source["calendar"]
    if (not dates or sessions != sorted(set(sessions)) or verified["date"] != source["date"]
            or any(set(values) != set(dates) for values in (verified["daily"], before, added, results))):
        raise ValueError("対象月とカレンダーを確認してください")
    periods = {}
    for d in dates:
        start = sessions.index(d)+1
        span = sessions[start:start+cash.HORIZON]
        if (len(span) != cash.HORIZON or span[-1] > source["date"]
                or periods and periods[next(reversed(periods))]["sessions"][-1] >= span[0]):
            raise ValueError("終了日が未到来か期間が重複します")
        codes = {k: r["code"] for k, r in source["packets"][d]["rows"].items()}
        if not codes or len(set(codes.values())) != len(codes):
            raise ValueError("当初の会社を確認できません")
        choices = selections(d, codes, verified["daily"][d], before[d], added[d], results[d])
        changes = {}
        for code in [*codes.values(), cash.check.ETF]:
            if any(code not in market.get(t, {}) for t in [d, *span]):
                raise ValueError("検査に必要な日足が不足しています")
            cash.positive(market[d][code]["C"])
            for t in span:
                for field in ("O", "C", "AdjFactor"):
                    value = market[t][code][field]
                    if value is None:
                        raise ValueError("比較期間に価格が確認できない日があります")
                    cash.positive(value)
            changes[code] = str(cash.check.percent(market, span, code))
        periods[d] = dict(choices, sessions=span, codes=codes, changes=changes)
    return periods


def evaluate_scope(periods, market, previous=None):
    dates = list(periods)
    if previous is not None and (previous["dates"] != dates or not previous["exact"]):
        raise ValueError("元の各月の試算と対象日が異なります")
    runs, pairs = {}, {}
    for bps in cash.COSTS:
        name = f"{PLAN['order']}_{bps}"
        batch = runs[name] = {k: cash.account(periods, k, bps, PLAN["order"], market) for k in GROUPS}
        for arm, account in batch.items():
            old_cash.verify(account, dates)
            if previous is not None and arm in TRACK and account != previous["runs"][name][TRACK[arm]]:
                raise ValueError("当初の会社と仮の金額を再現できません")
            if arm in PRIORITY and dates:
                selected = sum(row["states"][arm] == "selected" for row in periods.values())
                if selected != account["active"]+account["unused"] or account["positions"] != account["active"]:
                    raise ValueError("選択と仮配分が一致しません")
        pairs[name] = {k: old_cash.difference(batch, a, b, periods) for k, (a, b) in PAIRS.items()}
    return dict(dates=dates, runs=runs, pairs=pairs)


def calculate(source, verified, originals, extra, results, market, previous):
    if (previous["date"] != source["date"] or previous["primary"] != old_cash.PRIMARY
            or not set(source["overlap"]) <= source["packets"].keys()):
        raise ValueError("元の期間や条件が違います")
    with localcontext() as context:
        context.prec = 38
        periods = windows(source, verified, originals, extra, results, market)
        unseen = {d: row for d, row in periods.items() if d not in source["overlap"]}
        common = {d: row for d, row in periods.items() if all(row["options"].values())}
        values = dict(full=evaluate_scope(periods, market, previous["results"]["full"]),
                      new_dates=evaluate_scope(unseen, market, previous["results"]["new_dates"]),
                      common=evaluate_scope(common, market))
    data = dict(date=source["date"], version=1, source=digest(source), previous=digest(previous),
                schedule=digest(verified), decisions=digest(results), inputs=digest([originals, extra]),
                primary=old_cash.PRIMARY, plan=PLAN, daily=periods, results=values,
                retrospective=True, orders=False, new_models=0, changes_priority=False)
    return dict(data, checksum=digest(data))


def evaluate(args, *, save=False):
    records = []
    bundle = trial.prepare(args, observe=lambda first, extra: records.extend((first, extra)))
    root, samples, _, verified, source, _ = bundle
    results, fresh = trial.conduct(bundle)
    if fresh:
        raise ValueError("追加の照会はできません")
    trial.summarize(samples, results)
    first, extra = records
    for d, (plan, data) in samples.items():
        if (plan["calendar"] != digest(verified) or plan["original"] != digest(first[d])
                or plan["dialogue"] != digest(extra[d]) or plan["subjects"] != digest(data)):
            raise ValueError("予定・議論・候補が一致しません")
    base = root.parents[2]
    day = source["date"]
    previous = stored(base, day)
    market = cash.check.raw_prices(base, source)
    result = calculate(source, verified, first, extra, results, market, previous)
    fixed(base/trial.dates.NAME/"priority-cash", day, result, save)
    return result, bundle, results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trial.dates.filings.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    report, _, _ = evaluate(args, save=args.save)
    for scope, body in report["results"].items():
        print(scope, len(body["dates"]), "か月")
        if not body["dates"]:
            continue
        for k, account in body["runs"][report["primary"]].items():
            print(k, "仮の配分", account["positions"], "件、未配分", account["unused"], "か月、",
                  f'{D(account["net"]):+,.2f}円', "同額の比較用ETF", f'{D(account["totals"]["etf"]):+,.2f}円')
    print("事後探索。仮の追跡は最大2社、優先は最大1社。配当・税・損切り執行なし。注文なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
