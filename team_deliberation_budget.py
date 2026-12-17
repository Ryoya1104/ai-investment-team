"""注意書きと応答の4条件の仮配分を、固定した条件と対照する。"""
from __future__ import annotations

import argparse
from decimal import Decimal as D, localcontext

from earnings_study import read
from swing.forward import digest
import team_deliberation_cash as original
import team_deliberation_effects as effects
from team_deliberation_matrix import CELLS, EDGES
import team_monthly_cash as cash
from team_monthly_cash_view import verify
from team_session import fixed

NEW = tuple(arm+suffix for suffix in effects.REPEATS.values() for arm in CELLS[:2])


def differences(runs, dates, suffix):
    rows = {k: original.difference(runs, left+suffix, right+suffix, dates) for k, (left, right) in EDGES.items()}
    if not dates:
        return dict(pairs=rows, interaction=None)
    x = D(rows["guided"]["net"])-D(rows["plain"]["net"])
    y = D(rows["reply_note"]["net"])-D(rows["question_note"]["net"])
    if abs(x-y) > D("0.000001"):
        raise ValueError("追加の注意書きと応答の差が一致しません")
    return dict(pairs=rows, interaction=str(x))


def omit_one(periods, market, base, guided):
    if len(periods) < 2:
        return {}
    if set(guided) != set(periods):
        raise ValueError("月を除いた比較の期間が異なります")
    check = original.omit_one(periods, market, base["guided"])
    results = {}
    for d in periods:
        if any(abs(D(check[d][mode])-D(guided[d][mode])) > D("0.000001") for mode in ("rerun", "fixed")):
            raise ValueError("説明ありの元の月除外を再現できません")
        remaining = {k: v for k, v in periods.items() if k != d}
        a, b = [cash.account(remaining, name, cash.COSTS[0], cash.ORDER[0], market) for name in CELLS[:2]]
        for account in (a, b):
            verify(account, list(remaining))
        naive = D(base["plain"]["net"])-D(base["plain"]["daily"][d])
        recalculated = D(b["net"])-D(a["net"])
        contrast = {}
        for mode, value in [("rerun", recalculated), ("fixed", naive)]:
            prior = D(guided[d][mode])
            contrast[mode] = dict(plain=str(value), guided=str(prior), interaction=str(prior-value))
        results[d] = contrast
    return results


def simulate(source, chart, extra, market, prices, matrix, result, prior):
    if (prior["prices"] != digest(prices) or result["prices"] != digest(prices)
            or result["matrix"] != digest(matrix) or prior["primary"] != original.PRIMARY):
        raise ValueError("価格、4条件の記録、当初の試算が一致しません")
    windows = original.windows(source, chart, extra, prices)
    data = prices["horizons"][str(cash.HORIZON)]["daily"]
    current = effects.windows(data, matrix["observations"])
    for d, row in windows.items():
        row["groups"].update({k: current[d]["groups"][k]["members"] for k in NEW})
    results = {}
    with localcontext() as context:
        context.prec = 38
        for scope, previous in prior["results"].items():
            dates = previous["dates"]
            periods = {d: windows[d] for d in dates}
            runs, deltas = {}, {}
            for key, old in previous["runs"].items():
                order, cost = key.split("_")
                new = {name: cash.account(periods, name, int(cost), order, market) for name in NEW}
                for account in new.values():
                    verify(account, dates)
                runs[key] = new
                joined = dict(old, **new)
                deltas[key] = {}
                for mode, suffix in effects.REPEATS.items():
                    main = result["horizons"][str(cash.HORIZON)][mode]["results"][scope]
                    if main["with_cash"]["dates"] != dates:
                        raise ValueError("現金待機を含む比較の対象月が異なります")
                    comparison = differences(joined, periods, suffix)
                    if comparison["pairs"]["guided"] != previous["pairs"][key][mode]:
                        raise ValueError("元の仮配分の差を再現できません")
                    deltas[key][mode] = comparison
            primary = deltas[original.PRIMARY]["primary"]["pairs"]
            omissions = omit_one(periods, market, primary, previous["leave_out"])
            results[scope] = dict(dates=dates, excluded=previous["excluded"], runs=runs, effects=deltas, leave_out=omissions)
    data = dict(date=source["date"], version=1, baseline=digest(prior), effects=digest(result),
                orders=False, new_models=0, results=results)
    return dict(data, checksum=digest(data))


def evaluate(ref, inputs, *, save=False):
    source = inputs[0]
    result, matrix, prices, extra, market = effects.evaluate(ref, inputs)
    spec = cash.plan(ref.folder, source)
    root = ref.folder / "publications" / "reconsider" / ref.anchor
    chart = read(ref.folder / "scores" / (ref.anchor+".json"))
    first = cash.simulate(source, spec, chart, market, extra)
    fixed(ref.folder / "cash-with-filings", ref.anchor, first, False)
    prior = original.simulate(source, spec, chart, market, extra, first, prices)
    fixed(root / "cash", ref.anchor, prior, False)
    data = simulate(source, chart, extra, market, prices, matrix, result, prior)
    fixed(root / "budget", ref.anchor, data, save)
    return data, prior, result, matrix


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    effects.score.filings.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    data, *_ = evaluate(*effects.score.filing.load(args), save=args.save)
    for scope, summary in data["results"].items():
        print(scope, len(summary["dates"]), "か月", "比較外", summary["excluded"])
        if not summary["dates"]:
            continue
        for mode, row in summary["effects"][original.PRIMARY].items():
            print(mode, "仮の金額の差", {k: round(D(v["net"])) for k, v in row["pairs"].items()},
                  "応答による差の違い", round(D(row["interaction"])))
    print("固定した仮条件での事後研究。モデルの追加実行・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
