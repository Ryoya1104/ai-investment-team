"""観点ごとの枠を設けた抽選の平均と、当初の選定の差を分ける。"""
from __future__ import annotations

import argparse
from collections import defaultdict
from fractions import Fraction
import math
import random
from statistics import fmean, pvariance

from swing.daily import VIEWPOINT_ORDER
from swing.forward import digest
from swing.record_store import save_once
from swing.select import cap_by_viewpoint, day_seed
import team_history as history
import team_screen_history as screen
import team_screen_prices as prices

TYPES = ("trend", "breakout", "both")
CAP = 5


def distribution(a, b, c):
    """トレンドのみ・高値更新のみ・両方の採用数。一つの順列を両枠で共有する。"""
    if min(a, b, c) < 0:
        raise ValueError("候補数が負になっています")
    if a+b+c <= CAP:
        return {(a, b, c): Fraction(1)}
    if a+c < 3:  # トレンド該当を全て選んだあとには、高値更新のみが残る。
        return {(a, CAP-a-c, c): Fraction(1)}

    states = {(0, 0, 0): Fraction(1)}
    for _ in range(CAP):
        out = defaultdict(Fraction)
        for (i, j, k), p in states.items():
            x, y, z = a-i, b-j, c-k
            if i+k < 3:
                # トレンドが埋まるまで両方該当は必ずそこに入る。
                # 先に現れた高値更新のみの会社は2社までは次の枠で必ず選ばれる。
                if j == 2:
                    y = 0
            elif y+z:
                # トレンドが埋まったあとは両方該当も高値更新枠。余ればトレンドのみで補う。
                x = 0
            for count, taken in [(x, (i+1, j, k)), (y, (i, j+1, k)), (z, (i, j, k+1))]:
                if count:
                    out[taken] += p * Fraction(count, x+y+z)
        states = out
    if sum(states.values()) != 1:
        raise ValueError("構成の確率が一致しません")
    return dict(states)


def moments(values):
    sizes = tuple(map(len, values))
    if sum(sizes) <= CAP:
        raise ValueError("抽選がありません")
    means = [fmean(v) if v else 0 for v in values]
    var = [pvariance(v) if len(v) > 1 else 0 for v in values]
    cases = distribution(*sizes)
    # 構成ごとに、同じ観点の会社は交換可能。非復元で抽出した合計の分散を使う。
    levels, within = [], []
    for counts, p in cases.items():
        amount = math.fsum(k*m for k, m in zip(counts, means))
        levels.append((float(p), amount/CAP))
        inner = math.fsum(k*(n-k)*v/(n-1) for k, n, v in zip(counts, sizes, var) if n > 1)
        within.append(float(p)*inner/(CAP*CAP))
    center = math.fsum(p*m for p, m in levels)
    between = math.fsum(p*(m-center)**2 for p, m in levels)
    slots = {name: float(sum(k[i]*p for k, p in cases.items())) for i, name in enumerate(TYPES)}
    return dict(expected=center, composition=between, within=math.fsum(within), slots=slots)


def verify(day, selection):
    if history.CAP != CAP or list(VIEWPOINT_ORDER) != list(TYPES[:2]):
        raise ValueError("観点の順序か上限が変わっています")
    chosen, _ = cap_by_viewpoint(day, selection["new"], selection["active"].__getitem__, CAP, VIEWPOINT_ORDER)
    chosen.sort()
    random.Random(day_seed(day, "autovest-labels")).shuffle(chosen)
    if chosen != selection["shown"]:
        raise ValueError("当初の抽選と表示順を再現できません")


def daily(day, selection, recorded):
    verify(day, selection)
    groups = prices.pools(selection)
    observed = recorded["candidates"]
    if (set(groups["new"]) != set(observed)
            or any(prices.observed(groups[k], observed) != recorded["groups"][k]
                   for k in ("new", "shown", "omitted", *TYPES))):
        raise ValueError("抽選前後の価格が一致しません")
    if not groups["omitted"]:
        return "no_draw"
    if None in observed.values():
        return "missing"
    values = [[observed[k] for k in groups[name]] for name in TYPES]
    if not all(math.isfinite(v) for v in observed.values()):
        raise ValueError("価格が不正です")
    info = moments(values)
    pool = recorded["groups"]["new"]["mean"]
    actual = recorded["groups"]["shown"]["mean"]
    return dict(**info, pool=pool, actual=actual, etf=recorded["etf"],
                allocation=info["expected"]-pool, order=actual-info["expected"], difference=actual-pool,
                mix={name: dict(total=len(groups[name]), taken=len(set(groups[name]) & set(groups["shown"])))
                     for name in TYPES})


def summary(days, rows, skipped):
    seq = [rows[d] for d in days if d in rows]
    n = len(seq)
    excluded = {k: sum(skipped.get(d) == k for d in days) for k in ("pending", "no_draw", "missing")}
    if n+sum(excluded.values()) != len(days):
        raise ValueError("抽選日の内訳が一致しません")
    base = dict(total=len(days), days=n, excluded=excluded)
    if not n:
        return base
    means = {k: fmean(r[k] for r in seq)
             for k in ("etf", "pool", "expected", "actual", "allocation", "order", "difference")}
    if not math.isclose(means["difference"], means["allocation"]+means["order"], abs_tol=1e-10):
        raise ValueError("構成と並び順の差の合計が一致しません")
    # 当日の価格を固定し、各日の抽選を独立と仮定した場合だけの平均のばらつき。
    var = {k: math.fsum(r[k] for r in seq)/n**2 for k in ("composition", "within")}
    slots = {}
    for name in TYPES:
        before, shown = 0.0, 0
        for r in seq:
            parts = r["mix"]
            before += CAP*parts[name]["total"]/sum(x["total"] for x in parts.values())
            shown += parts[name]["taken"]
        slots[name] = dict(uniform=before/n, expected=fmean(r["slots"][name] for r in seq),
                           actual=shown/n)
    return dict(base, means=means, variance=var, shuffle_sd=math.sqrt(sum(var.values())), slots=slots)


def collect(selected, actual):
    if (actual["screen"] != digest(selected) or selected["date"] != actual["date"]
            or list(selected["rows"]) != list(actual["rows"])+list(actual["pending"])):
        raise ValueError("抽選の資料と営業日が一致しません")
    rows, skipped = {}, {}
    for day, selection in selected["rows"].items():
        if day in actual["pending"]:
            verify(day, selection)
            skipped[day] = "pending"
            continue
        item = daily(day, selection, actual["rows"][day])
        if isinstance(item, str):
            skipped[day] = item
        else:
            rows[day] = item
    results = {}
    for name in prices.SCOPES:
        days = prices.scope_days(name, list(selected["rows"]), actual["rows"], actual["pending"])
        s = results[name] = summary(days, rows, skipped)
        prev = actual["summary"][name]["drawings"]
        if (prev["days"] != s["days"] or s["days"] and
                (prev["means"]["shown"] != s["means"]["actual"] or prev["means"]["etf"] != s["means"]["etf"])):
            raise ValueError("以前の抽選日集計と異なります")
    data = dict(date=actual["date"], version=1, prices=digest(actual), rows=rows,
                skipped=skipped, summary=results, models=0, orders=False)
    return dict(data, checksum=digest(data))


def evaluate(args, *, save=False):
    folder, selected, actual = prices.validated(args)
    data = collect(selected, actual)
    path = folder / "screen-draw"
    if save:
        save_once(path, data["date"], data, indent=2)
    if data != prices.checked(path / (data["date"]+".json")):
        raise ValueError("抽選の平均が変わっています")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    screen.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    data = evaluate(args, save=args.save)
    for name, info in data["summary"].items():
        print(name, info["days"], "日", {k: round(v, 4) for k, v in info.get("means", {}).items()})
    print("当日の価格を固定した抽選条件の事後点検。将来の価格の予測や売買を含みません")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
