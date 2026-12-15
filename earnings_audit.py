"""事後の決算評価で単一銘柄への依存と資金制約の影響を点検する。"""
from __future__ import annotations

import argparse
import itertools
import math
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from statistics import mean

import earnings_study as events
from swing.account import simulate_account
from swing.backtest import BENCHMARK_CODE
from swing.chart_units import restore
from swing.compare import Costs, validate_prices
from swing.forward import digest
from swing.lead import exit_values
from swing.order_slip import make_slip
from swing.paper import DayRecord, Pick
from swing.record_store import save_once
from swing.rss import load_store, to5
from swing.sizing import SizingParams


def stability(rows, horizon):
    pool = [r for r in rows if r["numeric"]]
    key = str(horizon)

    def change(sample):
        if not sample:
            return None
        return mean(x[key]["text"] - x[key]["stock"] for x in sample)

    firms = sorted({r["code"] for r in pool})
    months = sorted({r["release"][:7] for r in pool})
    result = dict(delta=change(pool),
                  excluded={c: change([r for r in pool if r["code"] != c]) for c in firms},
                  months={m: change([r for r in pool if r["release"][:7] == m]) for m in months})
    n = sum(r["kept"] for r in pool)
    count = math.comb(len(pool), n)
    if 0 < n < len(pool) and count <= 100_000:
        actual = sum(r[key]["text"] for r in pool)
        values = [r[key]["stock"] for r in pool]
        result["combinations"] = count
        result["at_least"] = sum(sum(v) + 1e-12 >= actual for v in itertools.combinations(values, n))
    return result


def orders(data, rows, days, use_text):
    records = {d: DayRecord(d) for d in days}
    rejected = Counter()
    sizing = SizingParams()
    for row in sorted(rows, key=lambda x: (x["release"], x["code"])):
        if not row["numeric"]:
            continue
        if use_text and not row["kept"]:
            rejected["review"] += 1
            continue
        code, day = to5(row["code"]), row["release"]
        series = data[code]
        i = next((j for j, bar in enumerate(series) if bar.date == day), None)
        if day not in records or i is None or i < 9:
            raise ValueError("公表日の終値または損切り算出用の履歴が不足しています")
        levels = exit_values(series, i)
        slip = make_slip(code, "", series[i].c, *levels, sizing.capital_yen, sizing) if levels else None
        if not slip:
            rejected["sizing_or_stop"] += 1
            continue
        records[day].picks.append(Pick(code, "buy", slip.limit, slip.stop, slip.trail_width, slip.shares))
    return list(records.values()), rejected


def account_check(data, rows, days, use_text, order, *, detail=False):
    records, rejected = orders(data, rows, days, use_text)
    acct = simulate_account(data, records, order=order)
    if any(t.result.reason in ("missing_session", "split", "pending") for t in acct.trades):
        raise ValueError("約定の判定に必要な価格または分割処理を確認してください")
    available = {code: {b.date for b in bars} for code, bars in data.items()}
    validate_prices(acct, days, available)
    filled = [t for t in acct.trades if t.result.filled]
    net = Costs(slippage_bps=events.BPS).net_account(acct)
    if len(acct.trades) + len(acct.skipped) + sum(rejected.values()) != sum(r["numeric"] for r in rows):
        raise ValueError("見送りと注文の合計が一致しません")
    summary = dict(review=rejected["review"], sizing_or_stop=rejected["sizing_or_stop"],
                   capacity=len(acct.skipped), unfilled=len(acct.trades) - len(filled),
                   filled=len(filled), open=sum(t.result.reason == "open" for t in filled),
                   net_yen=net.last - net.start_yen if filled else None,
                   max_drawdown=net.max_drawdown if filled else None)
    if detail:
        summary["executions"] = [asdict(t) for t in filled]
    return summary


def market_window(report, market):
    rows = report["rows"]
    end = report["date"]
    first = min(r["release"] for r in rows)
    data = {code: [b for b in bars if b.date <= end] for code, bars in market.items()}
    days = [b.date for b in data[BENCHMARK_CODE] if b.date >= first]
    if not days or days != sorted(set(days)):
        raise ValueError("1306の日付の不足または重複")
    for row in rows:
        code = to5(row["code"])
        bars = data[code]
        if [b.date for b in bars if b.date >= first] != days:
            raise ValueError("決算比較の対象期間に日足の欠損があります")
        if any(not all(math.isfinite(x) and x > 0 for x in (b.o, b.h, b.l, b.c, b.volume))
               or not b.l <= min(b.c, b.o) <= max(b.c, b.o) <= b.h for b in bars):
            raise ValueError("株式の日足が不正です")
    return data, days


def audit(report, market):
    data, days = market_window(report, market)
    rows = report["rows"]
    result = dict(date=report["date"], reviewed_report=digest(report), last_session=days[-1],
                  stability={str(h): stability(rows, h) for h in events.HORIZONS}, accounts={})
    for order in ("low_first", "high_first"):
        base = account_check(data, rows, days, False, order)
        text = account_check(data, rows, days, True, order)
        gap = text["net_yen"] - base["net_yen"] if base["filled"] and text["filled"] else None
        result["accounts"][order] = dict(numeric=base, text=text, delta_yen=gap)
    return result


def replay(out, root):
    report = events.run(out, root)
    data, status = load_store(root, value_scale=1000)
    if status.errors or status.refetch:
        raise ValueError("再点検が必要です")
    splits = root / "splits.csv"
    if splits.exists():
        data = restore(data, splits)
    batch = events.read(out / "inputs" / (report["date"] + ".json"))["batch"]
    check = events.score(batch, data)
    if check != {k: v for k, v in report.items() if k != "fingerprint"}:
        raise ValueError("元の比較と再計算が一致しません")
    return report, data


def run(out, root):
    report, data = replay(out, root)
    result = audit(report, data)
    save_once(out / "audit", result["date"], result, indent=2)
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        result = run(args.out, args.root)
    except (KeyError, ValueError, OSError, TypeError) as exc:
        ap.error(str(exc))
    for h, stat in result["stability"].items():
        values = [x for x in stat["excluded"].values() if x is not None]
        if values:
            print(f"{h}営業日　1社除外した場合の差 {min(values)*100:+.2f}〜{max(values)*100:+.2f}pt")
        else:
            print(f"{h}営業日　1社除外の検査は保留")
    for order, data in result["accounts"].items():
        gap = data["delta_yen"]
        label = f"{gap:+,.0f}円" if gap is not None else "保留"
        print(order, "数値と文章併用の約定数", data["numeric"]["filled"], data["text"]["filled"],
              "控除後損益差", label)


if __name__ == "__main__":
    main()
