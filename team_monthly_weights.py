"""追跡した会社の単純平均から、100株ずつの月別試算に変わる段階を照合する。"""
from __future__ import annotations

import argparse
from decimal import Decimal as D, localcontext

from earnings_study import read
from swing.forward import digest
import team_monthly_attribution as attribution
import team_monthly_cash as cash
from team_monthly_cash_view import verify
from team_session import fixed

STAGES = ("tracked", "affordable", "selected", "filled", "weighted", "usage", "carried", "net")
BASE = D(cash.CASH)
HORIZON = str(cash.HORIZON)


def one_month(prices, group, month):
    members = group["members"]
    tracked = set(members)
    reasons, picked, legs = month["skipped"], month["selected"], month["legs"]
    selected, used = set(picked), set(legs)
    if (not tracked or group["status"] != "measured" or len(tracked) != len(members)
            or not tracked <= prices.keys() or len(selected) != len(picked) or len(selected) > cash.SLOTS
            or set(reasons.values())-{"outside", "slots", "opening"} or used & reasons.keys()
            or tracked != used | reasons.keys()
            or selected != used | {k for k, v in reasons.items() if v == "opening"}):
        raise ValueError("追跡対象と各段階の内訳が異なります")
    ready = sorted(k for k in tracked if reasons.get(k) != "outside")
    cohorts = dict(tracked=sorted(tracked), affordable=ready, selected=sorted(selected), filled=sorted(used))
    returns = {k: D(str(prices[k]))/100 for k in tracked}
    if not all(v.is_finite() for v in returns.values()):
        raise ValueError("元の価格が不正です")
    # 途中の等額比較に使う金額は毎月一定。各段階で残る会社がなければ全額現金扱い。
    values = {k: (sum(returns[s] for s in labels)*BASE/len(labels) if labels else D(0))
              for k, labels in cohorts.items()}
    attribution.check_cash(values["tracked"]*100/BASE, str(group["pct"]))
    capital = D(month["start"])
    principal = sum((D(v["principal"]) for v in legs.values()), D(0))
    if capital <= 0 or principal > capital or any(D(leg["principal"]) <= 0 for leg in legs.values()):
        raise ValueError("元の残高と投資額を照合できません")
    attribution.check_cash(principal, month["invested"])
    for label, leg in legs.items():
        attribution.check_cash(D(leg["principal"])*returns[label], leg["gross"])
        attribution.check_cash(D(leg["gross"])-D(leg["fees"]), leg["net"])
    gross = sum((D(v["gross"]) for v in legs.values()), D(0))
    fees = sum((D(v["fees"]) for v in legs.values()), D(0))
    attribution.check_cash(gross, month["gross"])
    attribution.check_cash(fees, month["fees"])
    attribution.check_cash(gross-fees, month["net"])
    attribution.check_cash(capital+gross-fees, month["end"])
    # 株数を固定した場合の銘柄別の金額比、未使用資金、繰越残高を順番に反映する。
    values.update(weighted=BASE*gross/principal if principal else D(0), usage=BASE*gross/capital,
                  carried=gross, net=gross-fees)
    return dict(members=cohorts, levels={k: str(v) for k, v in values.items()})


def difference(a, b):
    levels = {k: D(b[k])-D(a[k]) for k in STAGES}
    steps = {k: str(levels[k]-levels[prev]) for prev, k in zip(STAGES, STAGES[1:])}
    attribution.check_cash(levels["tracked"]+sum(D(v) for v in steps.values()), levels["net"])
    return dict(gaps={k: str(v) for k, v in levels.items()}, effects=steps)


def aggregate(rows, excluded):
    if not rows:
        return dict(months=0, excluded=excluded)
    output = dict(months=len(rows), excluded=excluded)
    for field in ("gaps", "effects"):
        keys = STAGES if field == "gaps" else STAGES[1:]
        output[field] = {}
        for k in keys:
            values = [D(r[field][k]) for r in rows.values()]
            total = sum(values)
            bounds = [str(total-x) for x in (max(values), min(values))] if len(values) > 1 else None
            output[field][k] = dict(total=str(total), positive=sum(v > 0 for v in values),
                                    negative=sum(v < 0 for v in values), omit_one=bounds)
    attribution.check_cash(D(output["gaps"]["tracked"]["total"])+sum(
        D(x["total"]) for x in output["effects"].values()), output["gaps"]["net"]["total"])
    return output


def run(prices, account, key, case, *, primary):
    keys = attribution.PAIRS[key]
    dates, runs = account["dates"], account["runs"][case]
    for k in keys:
        verify(runs[k], dates)
    comparable = set(primary["prices"]["dates"])
    todo = sorted(set(dates) & comparable)
    if not set(todo) <= set(prices["daily"]):
        raise ValueError("比較日に不足があります")
    rows = {}
    for day in todo:
        row = prices["daily"][day]
        a, b = [one_month(row["companies"], row["groups"][k], runs[k]["history"][day]) for k in keys]
        change = difference(a["levels"], b["levels"])
        attribution.check_cash(D(change["gaps"]["tracked"])*100/BASE, str(row["values"][key]))
        if case == attribution.cash_view.PRIMARY:
            attribution.check_cash(change["gaps"]["net"], primary["amounts"]["daily"][day]["net"])
        rows[day] = dict(before=a, after=b, **change)
    excluded = dict(price_only=sorted(comparable-set(todo)), money_only=sorted(set(dates)-set(todo)))
    summary = aggregate(rows, excluded)
    if todo and len(todo) == len(comparable):
        price = D(summary["gaps"]["tracked"]["total"])*100/BASE/len(todo)
        attribution.check_cash(price, str(primary["prices"]["mean"]))
    if todo and len(todo) == len(dates):
        a, b = [D(runs[k]["net"]) for k in keys]
        attribution.check_cash(summary["gaps"]["net"]["total"], b-a)
    return dict(rows=rows, summary=summary)


def analyze(prices, money, effects):
    if (digest(prices) != money["extra"] or effects["prices"] != digest(prices)
            or effects["cash"] != digest(money) or set(effects["pairs"]) != set(attribution.PAIRS)
            or prices["date"] != money["date"] or prices["date"] != effects["date"]):
        raise ValueError("使用した価格・資金の試算に差があります")
    results = {}
    with localcontext() as context:
        context.prec = 38
        for scope in ("full", "new_dates"):
            account = money["results"][scope]
            names = [f"{order}_{bps}" for bps in cash.COSTS for order in cash.ORDER]
            if set(names) != set(account["runs"]):
                raise ValueError("費用・順序の比較が不足しています")
            groups = results[scope] = {}
            for k, pair in effects["pairs"].items():
                primary = dict(prices=pair["returns"][HORIZON]["summary"][scope], amounts=pair["amounts"][scope])
                groups[k] = {case: run(prices["horizons"][HORIZON], account, k, case, primary=primary)
                             for case in names}
    data = dict(date=prices["date"], version=1, source=digest(effects), stages=list(STAGES),
                scale=int(BASE), results=results, excluded=money["excluded"], orders=False, models=0)
    return dict(data, checksum=digest(data))


def evaluate(folder, inputs, ref, *, save=False):
    if ref is None:
        raise ValueError("決算を含む4組の比較を使用してください")
    effects = attribution.evaluate(folder, inputs, ref)
    path = effects["date"]+".json"
    money = read(folder / "cash-with-filings" / path)
    prices = read(folder / "publications" / "comparisons" / path)
    data = analyze(prices, money, effects)
    fixed(folder / "weights", data["date"], data, save)
    return data, money


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    attribution.options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    data, _ = evaluate(*attribution.load(args, parser), save=args.save)
    for scope, pairs in data["results"].items():
        for key, cases in pairs.items():
            s = cases[attribution.cash_view.PRIMARY]["summary"]
            print(scope, key, s["months"], "回、各段階の差",
                  {k: round(D(v["total"])) for k, v in s.get("gaps", {}).items()})
    print("同額換算の比較から元の仮の損益まで。途中の比較額は残高ではありません")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
