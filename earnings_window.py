"""決算候補の1単元の制約と、最初の5営業日内に一度だけ指値を試す場合を比較する。"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from statistics import median

import earnings_audit as audit
import earnings_control as control
import earnings_study as study
import forecast_revision as revision
from candidate_order import contrast
from pullback_study import combine, fills
from swing.compare import checked_account
from swing.forward import COSTS, PATHS, digest, fingerprints
from swing.lead import LeadParams, exit_values
from swing.order_slip import make_slip, round_down, round_up
from swing.paper import DayRecord, Pick
from swing.record_store import save_once
from swing.rss import to5
from swing.sizing import SizingParams
from weekly_trials import SEED, intraday_path, metrics, summarize

WINDOW = 5


def check_day(series, i, sizing=SizingParams()):
    if i < LeadParams().stop_low_days - 1:
        raise ValueError("損切り算出用の履歴が不足しています")
    b = series[i]
    levels = exit_values(series, i)
    info = dict(date=b.date, cash=round_down(b.c) * sizing.lot, risk=None, status="invalid_levels")
    if not levels:
        return info, None
    width = round_down(b.c) - round_up(levels[0])
    if width <= 0:
        return info, None
    info["risk"] = width * sizing.lot
    cash = info["cash"] > sizing.capital_yen
    risk = info["risk"] > sizing.capital_yen * sizing.risk_fraction
    slip = make_slip(b.code, "", b.c, *levels, sizing.capital_yen, sizing)
    if not slip:
        info["status"] = ("both" if cash and risk else "cash" if cash else "risk" if risk else "invalid_levels")
        return info, None
    if cash or risk:
        raise ValueError("1単元の制約と作成した注文が矛盾します")
    info["status"] = "ready"
    return info, Pick(b.code, "buy", slip.limit, slip.stop, slip.trail_width, slip.shares)


def schedules(data, days, selected):
    base, _ = audit.orders(data, [dict(r, numeric=True) for r in selected], days, False)
    original = [DayRecord(d) for d in days]
    later = [DayRecord(d) for d in days]
    index = {d: i for i, d in enumerate(days)}
    last = {}
    traces = []
    for row in sorted(selected, key=lambda r: (r["release"], r["code"])):
        code, release = to5(row["code"]), row["release"]
        bars = data[code]
        start = index[release]
        i = next(j for j, b in enumerate(bars) if b.date == release)
        if (start + WINDOW >= len(days)
                or [b.date for b in bars[i:i + WINDOW + 1]] != days[start:start + WINDOW + 1]):
            raise ValueError("公表日から5営業日後までの日足が必要です")
        if start < last.get(code, 0):
            raise ValueError("同一銘柄の決算の待機期間が重なります")
        last[code] = start + WINDOW
        checks = []
        for offset in range(WINDOW):
            info, pick = check_day(bars, i + offset)
            checks.append(info)
            if pick:
                target = later if offset else original
                target[start + offset].picks.append(pick)
                break
        traces.append(dict(code=code, release=release, checks=checks,
                           signal=checks[-1]["date"] if pick else None,
                           order_day=days[start + offset + 1] if pick else None))
    if base != original:
        raise ValueError("公表日の注文が既存の決算比較と一致しません")
    extended, extra, overlap = combine(base, later)
    if overlap:
        raise ValueError("待機中の候補と当日の発表が重複しています")
    return base, extended, extra, traces


def delayed_orders(account, extra):
    results = {}
    for trade in account.trades:
        key = trade.signal_date, trade.code
        if key in extra:
            if key in results:
                raise ValueError("同じ日・銘柄に重複した注文記録があります")
            results[key] = "filled" if trade.result.filled else "unfilled"
    for d, c, reason in account.skipped:
        if (d, c) in extra:
            if (d, c) in results:
                raise ValueError("同じ日・銘柄に重複した注文記録があります")
            results[d, c] = reason
    if results.keys() != extra:
        raise ValueError("追加候補の注文結果が不足しています")
    return results


def compare(data, days, selected, paths=PATHS):
    if type(paths) is not int or paths < 1:
        raise ValueError("経路数は正の整数で指定してください")
    base, extended, extra, trace = schedules(data, days, selected)
    available = {c: {b.date for b in bars} for c, bars in data.items()}
    changed = len({d for d, _ in extra})
    samples = {"base": [], "window": []}
    shifts = []
    outcomes = {key: Counter() for key in sorted(extra)}
    for trial in range(paths):
        order = intraday_path(trial)
        before = checked_account(data, base, order, days, available, None)
        after = checked_account(data, extended, order, days, available, None) if extra else before
        for name, account, count in (("base", before, 0), ("window", after, changed)):
            if any(t.result.reason in ("pending", "split", "missing_session") for t in account.trades):
                raise ValueError("分割による中止または注文判定用の日足不足")
            samples[name].append(dict(trial=trial, **metrics(account, count)))
        a, b = fills(before), fills(after)
        shifts.append(dict(added=len(b & extra), displaced=len(a - b), gained=len(b - a - extra)))
        for key, status in delayed_orders(after, extra).items():
            outcomes[key][status] += 1
    for item in trace:
        key = item["signal"], item["code"]
        if key in outcomes:
            item["outcomes"] = dict(outcomes[key])
    return dict(selected=len(selected), initial=dict(Counter(t["checks"][0]["status"] for t in trace)),
                added_signals=len(extra), signals=trace, accounts=summarize(samples, contrast),
                fill_changes={k: median(r[k] for r in shifts) for k in shifts[0]},
                samples_digest=digest([samples, shifts]))


def selections(report, values, changes):
    keys = {(r["code"], r["release"]) for r in report["rows"]}
    if len(keys) != len(report["rows"]) or keys != values.keys() or keys != changes.keys():
        raise ValueError("親会社帰属利益・予想と決算の対象が異なります")
    if COSTS.slippage_bps != report["bps"] or COSTS.fee_yen or COSTS.ai_yen:
        raise ValueError("売買費用が既存の試算と異なります")
    groups = {name: [] for name in ("growth", "positive", "text", "upward")}
    for row in report["rows"]:
        key = row["code"], row["release"]
        if row["numeric"]:
            groups["growth"].append(row)
            if values[key] > 0:
                groups["positive"].append(row)
            if row["kept"]:
                groups["text"].append(row)
        if changes[key] == "up":
            groups["upward"].append(row)
    return groups


def experiment(report, market, values, changes, paths=PATHS):
    groups = selections(report, values, changes)
    data, days = audit.market_window(report, market)
    stamp = digest(fingerprints(data, days[-1]))
    return dict(date=report["date"], through=days[-1], stage="retrospective", model_calls=0,
                data=stamp, report=digest(report), paths=paths, seed=SEED, path_method="sha256-code-day-v1",
                costs=asdict(COSTS), sizing=asdict(SizingParams()), window=WINDOW,
                arms={k: compare(data, days, v, paths) for k, v in groups.items()})


def verified_inputs(out, root):
    locked = revision.original(out)
    day = locked["date"]
    report, market = audit.replay(out, root)
    if report["fingerprint"] != locked["fingerprint"]:
        raise ValueError("決算判定と価格比較の対象が異なります")
    prior = study.read(out / "control" / f"{day}.json")
    income = prior["input"]
    values = control.incomes(locked, income)
    if digest(prior) != digest(dict(control.compare(report, market, values), input=income)):
        raise ValueError("既存の親会社帰属利益の検証と一致しません")
    verified = revision.run(out, root)
    forecast = study.read(out / "forecasts" / f"{day}.json")
    if verified["forecasts"] != forecast["checksum"] or digest(
            {k: v for k, v in forecast.items() if k != "checksum"}) != forecast["checksum"]:
        raise ValueError("固定した通期予想の照合結果が変わりました")
    changes = revision.classify(locked, forecast["forecasts"])
    sources = dict(income=digest(income), forecasts=forecast["checksum"])
    return locked, report, market, values, changes, sources


def run(out, root):
    _, report, market, values, changes, sources = verified_inputs(out, root)
    result = dict(experiment(report, market, values, changes), **sources)
    save_once(out / "window_review", result["date"], result, indent=2)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = run(args.out, args.root)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        parser.error(str(exc))
    print("決算後の事後試算", result["through"], "まで")
    for name, arm in result["arms"].items():
        print(name, arm["selected"], "件", arm["initial"], "待機で追加", arm["added_signals"])
        for key, row in arm["accounts"].items():
            value = "保留" if row["profit"] is None else f'{row["profit"]:+,.2f}円'
            print(key, "約定数の中央値", row["fills"], "損益中央値", value)
        gap = arm["accounts"]["window"]["comparison"]
        print("同一経路の差", "保留" if "delta" not in gap else f'{gap["delta"]:+,.2f}円')


if __name__ == "__main__":
    main()
