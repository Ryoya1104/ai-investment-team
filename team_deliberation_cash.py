"""同じ追加質問に応答も添えたときの仮の金額と、その月を外した影響を照合する。"""
from __future__ import annotations

import argparse
from decimal import Decimal as D, localcontext

from earnings_study import read
from swing.forward import digest
import team_deliberation_score as score
import team_monthly_cash as cash
from team_monthly_cash_view import verify
from team_monthly_score import signs
from team_session import fixed

GROUPS = ("original", *score.trial.ARMS, "single", "all")
CHECKS = dict(original="filing_lead", single="filing_single", all="all")
PRIMARY = f"{cash.ORDER[0]}_{cash.COSTS[0]}"


def windows(source, chart, extra, prices):
    if (extra["chart"] != digest(chart) or prices["prices"] != digest(extra)
            or prices["source"] != digest(source) or prices["primary"] != str(cash.HORIZON)):
        raise ValueError("当初の日足・決算版と評価の比較元が一致しません")
    original, _ = cash.periods(source, chart, extra)
    block = prices["horizons"][str(cash.HORIZON)]
    monthly = {}
    for d, day in block["daily"].items():
        if day["status"] != "ready":
            continue
        if (d not in original or set(day["groups"]) != set(GROUPS)
                or [day["first"], day["last"]] != [original[d]["sessions"][i] for i in (0, -1)]):
            raise ValueError("同じ日・同じ期間で仮配分を再現できません")
        choices = {k: g["members"] for k, g in day["groups"].items()}
        if any(sorted(choices[k]) != sorted(original[d]["groups"][v]) for k, v in CHECKS.items()):
            raise ValueError("当初の追跡先が違います")
        monthly[d] = dict(original[d], groups=choices)
    return monthly


def difference(batch, left, right, periods):
    x, y = batch[left], batch[right]
    if not periods:
        return dict(months=0)
    tracking, allocated, carry, by_day = [], [], [], {}
    for d, window in periods.items():
        a, b = x["history"][d], y["history"][d]
        changed = set(window["groups"][left]) != set(window["groups"][right])
        if changed:
            tracking.append(d)
        if set(a["legs"]) != set(b["legs"]):
            allocated.append(d)
            if not changed:
                carry.append(d)
        by_day[d] = D(b["net"])-D(a["net"])
    total = D(y["net"])-D(x["net"])
    if abs(sum(by_day.values())-total) > D("0.000001"):
        raise ValueError("月別の差と残高の差が一致しません")
    return dict(months=len(periods), tracking=tracking, allocated=allocated, carry=carry,
                net=str(total), signs=signs(list(by_day.values())), daily={k: str(v) for k, v in by_day.items()})


def omit_one(periods, market, primary):
    if len(periods) < 2:
        return {}
    omitted = {}
    for leave in periods:
        remaining = {d: row for d, row in periods.items() if d != leave}
        a, b = [cash.account(remaining, arm, cash.COSTS[0], cash.ORDER[0], market)
                for arm in score.PAIRS["primary"]]
        for account in (a, b):
            verify(account, list(remaining))
        fixed_path = D(primary["net"])-D(primary["daily"][leave])
        omitted[leave] = dict(rerun=str(D(b["net"])-D(a["net"])), fixed=str(fixed_path))
    return omitted


def compare(periods, market, previous):
    dates = list(periods)
    if dates != sorted(dates) or not set(dates) <= set(previous["dates"]):
        raise ValueError("当初の試算と対象月が対応しません")
    exact = dates == previous["dates"]
    runs, pairs = {}, {}
    for bps in cash.COSTS:
        for order in cash.ORDER:
            name = f"{order}_{bps}"
            batch = {arm: cash.account(periods, arm, bps, order, market) for arm in GROUPS}
            for arm, account in batch.items():
                verify(account, dates)
                if exact and arm in CHECKS and account != previous["runs"][name][CHECKS[arm]]:
                    raise ValueError("当初の損益・繰り越しを再現できません")
            runs[name] = batch
            pairs[name] = {k: difference(batch, a, b, periods) for k, (a, b) in score.PAIRS.items()}
    omitted = omit_one(periods, market, pairs[PRIMARY]["primary"])
    return dict(dates=dates, exact=exact, runs=runs, pairs=pairs, leave_out=omitted)


def simulate(source, spec, chart, market, extra, previous, prices):
    cases = windows(source, chart, extra, prices)
    scopes = prices["horizons"][str(cash.HORIZON)]["results"]
    results = {}
    with localcontext() as context:
        context.prec = 38
        for name in score.SCOPES:
            included = {d: cases[d] for d in sorted(cases) if name == "full" or d not in source["overlap"]}
            if scopes[name]["dates"] != list(included):
                raise ValueError("価格の比較と試算の対象日が一致しません")
            record = compare(included, market, previous["results"][name])
            results[name] = dict(record, excluded=scopes[name]["excluded"])
    data = dict(date=source["date"], version=1, prices=digest(prices), plan=digest(spec),
                previous=digest(previous), primary=PRIMARY, results=results, orders=False, new_models=0)
    return dict(data, checksum=digest(data))


def evaluate(ref, inputs, *, save=False):
    source = inputs[0]
    spec = cash.plan(ref.folder, source)
    prices, market, studies, extra = score.evaluate(ref, inputs)
    chart = read(ref.folder / "scores" / (ref.anchor+".json"))
    previous = cash.simulate(source, spec, chart, market, extra)
    fixed(ref.folder / "cash-with-filings", ref.anchor, previous, False)
    report = simulate(source, spec, chart, market, extra, previous, prices)
    folder = ref.folder / "publications" / "reconsider" / ref.anchor
    fixed(folder / "cash", ref.anchor, report, save)
    return report, prices, studies


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    score.filings.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    data, *_ = evaluate(*score.filing.load(args), save=args.save)
    for scope, result in data["results"].items():
        print(scope, len(result["dates"]), "か月、当初の対象月と同じ", result["exact"], "除外", result["excluded"])
        if not result["dates"]:
            continue
        for case, rows in result["pairs"].items():
            print(case, "応答追加 − 質問のみの差（円）", {k: round(D(rows[k]["net"]))
                                               for k in ("primary", "again", "reverse")})
        for item in ("rerun", "fixed"):
            diffs = [D(r[item]) for r in result["leave_out"].values()]
            if diffs:
                print(item, "1か月除いた差の幅（円）", round(min(diffs)), round(max(diffs)))
    print("過去の仮の配分。発注・追加モデルの実行なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
