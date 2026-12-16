"""月初の追跡先と仮配分の違いを会社別に分解し、元の集計と照合する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from decimal import Decimal as D, localcontext
import math
from pathlib import Path
from statistics import fmean

from earnings_study import read
from swing.forward import digest
import team_history as history
from team_inputs import private_folder
import team_monthly_cash as cash
import team_monthly_cash_view as cash_view
import team_monthly_filing_trial as filing
import team_monthly_trial as monthly
from team_session import fixed

PAIRS = dict(chart_gap=("chart_single", "chart_lead"), filing_gap=("filing_single", "filing_lead"),
             single_shift=("chart_single", "filing_single"), lead_shift=("chart_lead", "filing_lead"))
KINDS = ("added", "removed", "common")
EPSILON = D("0.000001")


def equal(a, b):
    if not math.isclose(a, b, rel_tol=0, abs_tol=1e-9):
        raise ValueError("会社ごとの寄与と価格差が一致しません")


def check_cash(a, b):
    if abs(D(a)-D(b)) > EPSILON:
        raise ValueError("仮配分の差と口座別の試算が一致しません")


def kind(label, first, last):
    if label not in first and label not in last:
        return "neither"
    if label in first and label in last:
        return "common"
    return "added" if label in last else "removed"


def selections(row, keys):
    output = []
    for k in keys:
        actual = k if k in row["groups"] else k.removeprefix("chart_")
        members = row["groups"][actual]["members"]
        if len(members) != len(set(members)) or not set(members) <= row["companies"].keys():
            raise ValueError("追跡対象が異なります")
        output.append(set(members))
    return output


def decompose(row, keys, expected):
    first, last = selections(row, keys)
    if not first or not last:
        raise ValueError("追跡なしは価格の差を求められません")
    etf = row["benchmark_pct"]
    companies = {}
    for label in sorted(first | last):
        price = row["companies"][label]
        a, b = int(label in first)/len(first), int(label in last)/len(last)
        contribution = (b-a)*(price-etf)
        companies[label] = dict(change=kind(label, first, last), price=price, before=a, after=b,
                                contribution=contribution)
    terms = {k: math.fsum(v["contribution"] for v in companies.values() if v["change"] == k) for k in KINDS}
    equal(math.fsum(terms.values()), expected)
    return dict(gap=expected, changed=first != last, etf=etf, companies=companies, terms=terms)


def summarize(daily, expected, excluded):
    if not daily:
        return dict(days=0, excluded=excluded)
    mean = fmean(r["gap"] for r in daily.values())
    equal(mean, expected)
    terms = {k: fmean(r["terms"][k] for r in daily.values()) for k in KINDS}
    equal(math.fsum(terms.values()), mean)
    omitted = {}
    if len(daily) > 1:
        omitted = {d: fmean(v["gap"] for t, v in daily.items() if t != d) for d in daily}
    changed = [r["gap"] for r in daily.values() if r["changed"]]
    return dict(days=len(daily), excluded=excluded, changed=len(changed), mean=mean, terms=terms,
                changed_mean=fmean(changed) if changed else None, positive=sum(v > 0 for v in changed),
                negative=sum(v < 0 for v in changed), zero=sum(v == 0 for v in changed),
                counts=dict(Counter(v["change"] for r in daily.values() for v in r["companies"].values())),
                excluding_one=omitted)


def price_effect(period, key, with_filings):
    first = period["comparisons"]["full"]
    if with_filings:
        days = first["dates"]
        gaps = {d: period["daily"][d]["values"][key] for d in days}
    else:
        gaps = {d: v["delta"] for d, v in first["initial"]["paired"].items()}
    daily = {d: decompose(period["daily"][d], PAIRS[key], gap) for d, gap in gaps.items()}
    scopes = {}
    for scope, compared in period["comparisons"].items():
        group = compared if with_filings else compared["initial"]
        days = group["dates"] if with_filings else list(group["paired"])
        expected = group["means"][key if with_filings else "delta"] if days else None
        if len(days) != group["days"] or len(days) != len(set(days)) or not set(days) <= daily.keys():
            raise ValueError("価格の比較対象日が一致しません")
        summary = summarize({d: daily[d] for d in days}, expected, group["skipped"])
        if len(days) > 1:
            check = group["excluding_one"][key] if with_filings else group["excluding_one"]
            values = summary["excluding_one"].values()
            equal(min(values), check["low"])
            equal(max(values), check["high"])
        scopes[scope] = dict(summary, dates=days)
    return dict(daily=daily, summary=scopes, not_due=period["not_due"])


def cash_month(a, b, row, keys):
    first, last = selections(row, keys)
    left, right = a["legs"], b["legs"]
    for account, selected in ((a, first), (b, last)):
        used, unused = set(account["legs"]), set(account["skipped"])
        if used & unused or used | unused != selected:
            raise ValueError("追跡対象と仮配分・見送った理由が一致しません")
    companies = {}
    for label in sorted(first | last):
        x = D(left.get(label, {}).get("net", 0))
        y = D(right.get(label, {}).get("net", 0))
        companies[label] = dict(choice=kind(label, first, last), allocation=kind(label, left, right),
                                before=str(x), after=str(y), contribution=str(y-x),
                                before_skip=a["skipped"].get(label), after_skip=b["skipped"].get(label))
    net = D(b["net"])-D(a["net"])
    check_cash(net, sum(D(c["contribution"]) for c in companies.values()))
    return dict(companies=companies, net=str(net), etf=str(D(b["etf"])-D(a["etf"])),
                changed=first != last, allocated_changed=set(left) != set(right))


def cash_effect(account, daily, keys):
    dates = account["dates"]
    left, right = (account["runs"][cash_view.PRIMARY][k] for k in keys)
    for group in (left, right):
        cash_view.verify(group, dates)
    if not dates:
        return dict(days=0)
    monthly_rows = {d: cash_month(left["history"][d], right["history"][d], daily[d], keys) for d in dates}
    values = list(monthly_rows.values())
    net = sum(D(v["net"]) for v in values)
    etf = sum(D(v["etf"]) for v in values)
    check_cash(net, D(right["net"])-D(left["net"]))
    check_cash(etf, D(right["totals"]["etf"])-D(left["totals"]["etf"]))
    terms = {k: sum((D(c["contribution"]) for v in values for c in v["companies"].values()
                     if c["allocation"] == k), D(0)) for k in KINDS}
    check_cash(sum(terms.values()), net)
    return dict(days=len(values), changed=sum(v["changed"] for v in values),
                allocated_changed=sum(v["allocated_changed"] for v in values), net=str(net), etf=str(etf),
                relative=str(net-etf), terms={k: str(v) for k, v in terms.items()}, daily=monthly_rows)


def analyze(source, prices, money, with_filings):
    if digest(prices) != money["extra" if with_filings else "chart"]:
        raise ValueError("追跡先と金額の算出に使った価格が異なります")
    if source["date"] != money["date"] or source["date"] != prices["date"]:
        raise ValueError("集計日が異なります")
    keys = list(PAIRS) if with_filings else ["chart_gap"]
    horizons = prices["horizons"]
    daily = horizons[str(cash.HORIZON)]["daily"]
    outputs = {}
    with localcontext() as context:
        context.prec = 38
        for k in keys:
            returns = {str(h): price_effect(horizons[str(h)], k, with_filings) for h in history.PERIODS}
            amounts = {name: cash_effect(account, daily, PAIRS[k]) for name, account in money["results"].items()}
            outputs[k] = dict(groups=list(PAIRS[k]), returns=returns, amounts=amounts)
    data = dict(date=source["date"], with_filings=with_filings, source=digest(source), prices=digest(prices),
                cash=digest(money), excluded=money["excluded"], pairs=outputs)
    return dict(data, checksum=digest(data))


def evaluate(folder, inputs, ref=None, *, save=False):
    source = inputs[0]
    money = cash.evaluate(folder, inputs, ref)
    path = folder / ("publications/comparisons" if ref is not None else "scores")
    prices = read(path / (source["date"] + ".json"))
    result = analyze(source, prices, money, ref is not None)
    target = folder / ("attribution-with-filings" if ref is not None else "attribution")
    fixed(target, source["date"], result, save)
    return result


def load(args, parser):
    if bool(args.archive) != bool(args.snapshot):
        parser.error("決算追加時は履歴の保存先と取得日を両方指定してください")
    folder = private_folder(args.folder)
    if args.archive:
        ref, inputs = filing.load(args)
    else:
        ref = None
        inputs = monthly.load(folder, args.from_month, args.as_of, args.prior)
    return folder, inputs, ref


def options(parser):
    monthly.add_options(parser)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--snapshot", type=date.fromisoformat)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    result = evaluate(*load(args, parser), save=args.save)
    for key, pair in result["pairs"].items():
        for scope, summary in pair["returns"][str(cash.HORIZON)]["summary"].items():
            amount = pair["amounts"][scope]
            print(key, scope, "価格の比較", summary["days"], "回、追跡先の違い", summary.get("changed", 0),
                  "回、差", round(summary["mean"], 4) if summary["days"] else "対象外", "ポイント",
                  "仮の差", round(D(amount["net"])) if amount["days"] else "対象外", "円")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
