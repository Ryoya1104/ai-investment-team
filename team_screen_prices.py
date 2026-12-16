"""抽出の各段階と最大5社の抽選を、同じ営業日と比較ETFで点検する。"""
from __future__ import annotations

import argparse
from collections import deque
import math
from statistics import fmean, median

from earnings_study import read
import light_day
from swing.forward import digest
from swing.record_store import save_once
import team_history as history
import team_prices
import team_screen_history as screen

STAGES = screen.STAGES
ETF = light_day.BENCHMARK_CODE
HORIZON = history.PRIMARY
SCOPES = ("full", "first", "other", *[f"phase{i}" for i in range(HORIZON)])


def pools(row):
    groups = {name: list(row[name]) for name in STAGES}
    if any(len(values) != len(set(values)) or ETF in values for values in groups.values()):
        raise ValueError("各段階に重複か比較対象があります")
    if any(not set(groups[b]) <= set(groups[a]) for a, b in zip(STAGES, STAGES[1:])):
        raise ValueError("段階別の会社が一致しません")
    if len(row["shown"]) != min(len(row["new"]), history.CAP):
        raise ValueError("AIへ渡す件数が異なります")
    new, chosen = set(row["new"]), set(row["shown"])
    groups.update(ongoing=sorted(set(row["active"])-new), omitted=sorted(new-chosen))
    for key in ("trend", "breakout", "both"):
        groups[key] = []
    for code in groups["new"]:
        views = set(row["active"][code])
        if not views or not views <= {"trend", "breakout"}:
            raise ValueError("抽出時の観点が異なります")
        key = "both" if len(views) > 1 else next(iter(views))
        groups[key].append(code)
    return groups


def observed(codes, price):
    values = [price[k] for k in codes if price[k] is not None]
    return dict(total=len(codes), priced=len(values), missing=len(codes)-len(values),
                mean=fmean(values) if values else None)


def price(window, code, day, sessions):
    bars = [day_data.get(code) for _, day_data in window]
    if any(b is None for b in bars):
        return None
    return team_prices.change(bars, code, day, sessions)


def daily(window, selection, previous=None, expected=None):
    day = window[0][0]
    sessions = [d for d, _ in list(window)[1:]]
    if len(sessions) != HORIZON or [day, *sessions] != sorted({day, *sessions}):
        raise ValueError("比較する営業日が不足または重複しています")
    groups = pools(selection)
    prices = {k: price(window, k, day, sessions) for k in groups["continuous"]}
    etf = price(window, ETF, day, sessions)
    if etf is None:
        raise ValueError("比較ETFの日足がそろいません")
    if previous is not None:
        labels = {k: v["code"] for k, v in previous["rows"].items()}
        if (not expected or list(labels.values()) != groups["shown"] or expected["date"] != day
                or expected["first"] != sessions[0] or expected["last"] != sessions[-1]
                or etf != expected["benchmark_pct"] or expected["companies"] != {k: prices[c] for k, c in labels.items()}):
            raise ValueError("月初の会社と原記録の価格を照合できません")
    return dict(first=sessions[0], last=sessions[-1], etf=etf, monthly=previous is not None,
                groups={key: observed(codes, prices) for key, codes in groups.items()},
                absent=[c for c, value in prices.items() if value is None],
                candidates={c: prices[c] for c in groups["new"]})


def shifts(rowset, keys):
    if not rowset:
        return dict(days=0)
    series = {k: [r["groups"][k]["mean"] for r in rowset] for k in keys}
    series["etf"] = [r["etf"] for r in rowset]
    means = {k: fmean(seq) for k, seq in series.items()}
    effect = {}
    for a, b in zip(("etf", *keys), keys):
        gap = [y-x for x, y in zip(series[a], series[b], strict=True)]
        effect[b] = dict(earlier=a, mean=fmean(gap), median=median(gap), up=sum(v > 0 for v in gap),
                         down=sum(v < 0 for v in gap), equal=sum(v == 0 for v in gap))
    gap = means[keys[-1]]-means["etf"]
    if not math.isclose(math.fsum(x["mean"] for x in effect.values()), gap, rel_tol=0, abs_tol=1e-9):
        raise ValueError("段階間の差の合計が異なります")
    return dict(days=len(rowset), means=means, steps=effect, gap=gap)


def scope_days(scope, order, data, pending):
    if scope.startswith("phase"):
        return order[int(scope[-1])::HORIZON]
    if scope == "full":
        return order
    return [d for d in order if (data.get(d) or pending[d])["monthly"] == (scope == "first")]


def summarize(data, pending):
    order = sorted(set(data) | set(pending))
    if set(data) & set(pending) or order != list(data)+list(pending):
        raise ValueError("営業日が重複しているか判定順が異なります")
    results = {}
    for scope in SCOPES:
        dates = scope_days(scope, order, data, pending)
        ready = [data[d] for d in dates if d in data]
        valid = [r for r in ready if all(r["groups"][s]["priced"] for s in STAGES)]
        complete = [r for r in valid if not r["absent"]]
        first_days = [r for r in valid if not r["groups"]["new"]["missing"]]
        draws = [r for r in first_days if r["groups"]["omitted"]["total"]]
        groups = {}
        for key in (*STAGES, "omitted", "ongoing", "trend", "breakout", "both"):
            observations = [r for r in ready if r["groups"][key]["priced"]]
            totals = {k: sum(r["groups"][key][k] for r in ready) for k in ("total", "priced", "missing")}
            if totals["total"] != totals["priced"] + totals["missing"]:
                raise ValueError("欠測件数が一致しません")
            groups[key] = dict(counts=totals, study=shifts(observations, [key]))
        results[scope] = dict(cases=len(dates), available=len(ready), pending=len(dates)-len(ready),
                              groups=groups, common=shifts(valid, STAGES), complete=shifts(complete, STAGES),
                              full_pool=shifts(first_days, ("new", "shown")),
                              drawings=shifts(draws, ("omitted", "shown")))
    return results


def collect(screened, source, original, get_quotes, progress=None):
    days = source["calendar"][history.WINDOW-1:]
    period = original["horizons"][str(HORIZON)]
    selections = screened["rows"]
    if (list(selections) != days or original["source"] != digest(source) or screened["source"] != digest(source)
            or screened["horizon"] != HORIZON or screened["stage_names"] != list(STAGES)
            or screened["date"] != source["date"] or original["date"] != source["date"]):
        raise ValueError("営業日か段階別の元資料に差があります")
    window = deque(maxlen=HORIZON+1)
    rows, pending = {}, {}
    for day in days:
        window.append((day, get_quotes(day)))
        if len(window) > HORIZON:
            d = window[0][0]
            rows[d] = daily(window, selections[d], source["packets"].get(d), period["daily"].get(d))
            if progress:
                progress(d, len(rows))
    for d in days[len(rows):]:
        pending[d] = dict(monthly=d in source["packets"], available=len(days)-days.index(d)-1)
    if (set(period["daily"]) != {d for d, v in rows.items() if v["monthly"]}
            or period["not_due"] != {d: v["available"] for d, v in pending.items() if v["monthly"]}):
        raise ValueError("月初の比較日を照合できません")
    totals = summarize(rows, pending)
    data = dict(date=source["date"], version=1, screen=digest(screened), original=digest(original),
                horizon=HORIZON, rows=rows, pending=pending, summary=totals, orders=False, models=0)
    return dict(data, checksum=digest(data))


def checked(path):
    data = read(path)
    if data["checksum"] != digest({k: v for k, v in data.items() if k != "checksum"}) or data["date"] != path.stem:
        raise ValueError("記録の指紋が異なります")
    return data


def validated(args):
    folder, spec, source, _ = screen.inputs(args)
    selected, actual = paired(folder, spec, source)
    return folder, selected, actual


def paired(folder, spec, source):
    file = spec["date"]+".json"
    selected = checked(folder / "screen-history" / file)
    actual = checked(folder / "screen-prices" / file)
    scores = checked(folder / "scores" / file)
    if (selected["source"] != digest(source) or actual["screen"] != digest(selected)
            or actual["original"] != digest(scores) or scores["source"] != digest(source)
            or selected["stage_names"] != list(STAGES) or actual["horizon"] != HORIZON
            or actual["summary"] != summarize(actual["rows"], actual["pending"])
            or list(selected["rows"]) != list(actual["rows"])+list(actual["pending"])):
        raise ValueError("元の資料と段階別の比較が一致しません")
    for day, item in actual["rows"].items():
        groups = pools(selected["rows"][day])
        if (item["monthly"] != (day in spec["dates"]) or set(groups["new"]) != set(item["candidates"])
                or any(len(v) != item["groups"][k]["total"] for k, v in groups.items())):
            raise ValueError("元の会社数・候補日を照合できません")
        if item["monthly"]:
            company = source["packets"][day]["rows"]
            expected = scores["horizons"][str(HORIZON)]["daily"][day]
            if (item["etf"] != expected["benchmark_pct"] or
                    {k: item["candidates"][v["code"]] for k, v in company.items()} != expected["companies"]):
                raise ValueError("月初の価格と照合できません")
    return selected, actual


def evaluate(folder, spec, source, hashes, *, save=False, progress=None):
    day = source["date"]
    screened = checked(folder / "screen-history" / (day+".json"))
    scores = checked(folder / "scores" / (day+".json"))

    wanted = {code for row in screened["rows"].values() for code in row["continuous"]} | {ETF}

    def quotes(d):
        listing, _, bars = history.one_day(folder / "cache", d, hashes[d])
        return {code: light_day.checked_bar(bars[code]) for code in listing.keys() & bars.keys() & wanted}

    data = collect(screened, source, scores, quotes, progress)
    target = folder / "screen-prices"
    if save:
        save_once(target, day, data, indent=2)
    if data != checked(target / (day+".json")):
        raise ValueError("段階ごとの価格比較が変わりました")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    screen.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)

    def progress(day, count):
        if count % 100 == 0:
            print(day, count, "日確認", flush=True)
    data = evaluate(*screen.inputs(args), save=args.save, progress=progress)
    for k, row in data["summary"].items():
        common = row["common"]
        print(k, common["days"], "日、未到来", row["pending"],
              {s: round(v, 4) for s, v in common.get("means", {}).items()})
    print("後から調べた価格の比較。配当・費用・税や実際の取引を含みません")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
