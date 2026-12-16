"""固定済みの研究評価と同じ期間の値動きを照合する。配当等や実現損益は扱わない。"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time
import math

from earnings_study import read
import light_study
from light_windows import root_dir
from swing.backtest import BENCHMARK_CODE
from swing.bars import readjust
from swing.forward import JST, digest
from swing.record_store import save_once
import team_exchange
import team_forward


def change(series, code, day, sessions):
    if series is None:
        return None
    prices = [b for b in series if b.date >= day]
    if ([b.date for b in prices] != [day, *sessions] or any(b.code != code for b in prices)
            or any(not math.isfinite(x) or x <= 0 for b in prices for x in (b.o, b.c, b.factor))):
        raise ValueError("営業日・銘柄または比較期間の価格が不正です")
    # 判定日以前の株価を起点にしない。始値と終値を同じ分割調整の基準にそろえる。
    bars = readjust(prices[1:])
    return (bars[-1].ac / bars[0].ao - 1) * 100


def groups(initial):
    rows = initial["rows"]
    result = {"all": list(rows), "screen": [k for k, v in rows.items() if v["gate"] == "passed"]}
    for method in ("single", "lead"):
        priority = initial[method]
        result[method] = [] if priority == team_exchange.SKIP else [priority]
        for view in team_exchange.APPRAISE:
            result[f"{method}_{view}"] = [k for k, v in rows.items() if v[method]["評価"] == view]
    return result


def aggregate(labels, changes, benchmark):
    absent = [k for k in labels if changes[k] is None]
    if not labels or absent:
        return dict(members=labels, absent=absent, status="missing" if absent else "no_selection")
    mean = math.fsum(changes[k] for k in labels) / len(labels)
    return dict(members=labels, absent=[], status="measured", pct=mean, difference_pp=mean - benchmark)


def measure(reg, horizon, market):
    if horizon not in team_forward.HORIZONS:
        raise ValueError("予定していない比較期間です")
    days = reg["scheduled"][:horizon]
    initial, day = reg["initial"], reg["date"]
    etf = change(market.get(BENCHMARK_CODE), BENCHMARK_CODE, day, days)
    if etf is None:
        raise ValueError("比較ETFの価格がありません")
    changes = {label: change(market.get(row["code"]), row["code"], day, days)
               for label, row in initial["rows"].items()}
    baskets = {k: aggregate(labels, changes, etf) for k, labels in groups(initial).items()}
    items = {k: aggregate([k], changes, etf) for k in changes}
    return dict(date=day, first=days[0], last=days[-1], horizon=horizon, registration=reg["checksum"],
                benchmark_pct=etf, companies=items, groups=baskets,
                status="partial" if any(v is None for v in changes.values()) else "measured")


def verify_original(root, reg):
    day = reg["date"]
    _, _, sha = light_study.inputs(root, day)
    study = light_study.read_saved(root, day, sha)
    initial = reg["initial"]
    if (digest(study) != initial["study"] or
            study["labels"] != {label: r["code"] for label, r in initial["rows"].items()}):
        raise ValueError("元の候補と銘柄の対応を確認できません")


def evaluate(root, ledger, day, clock, *, save=False, observe=None):
    reg = team_forward.load(ledger / (day + ".json"))
    verify_original(root, reg)
    current = clock()
    if not current.tzinfo or current < team_forward.stamp(reg["frozen_at"]):
        raise ValueError("現在時刻が事前登録より前です")
    results = {}
    for horizon in team_forward.HORIZONS:
        target = reg["scheduled"][horizon-1]
        ready = datetime.combine(date.fromisoformat(target), time(16, 30), JST)
        folder = ledger.parent / "outcomes" / str(horizon)
        path = folder / f"{day}.json"
        if current < ready:
            if path.exists():
                raise ValueError("未来の評価結果があります")
            results[horizon] = dict(last=target, status="not_due")
            continue
        if not (root / "audit" / f"{target}.json").exists():
            if path.exists():
                raise ValueError("採点済みの日足の照合記録がありません")
            results[horizon] = dict(last=target, status="awaiting_data")
            continue
        audit, coverage, sha = light_study.inputs(root, target)
        market, _ = light_study.market(root, target, audit, coverage)
        record = dict(measure(reg, horizon, market), audit=sha)
        result = dict(record, checksum=digest(record))
        if save:
            save_once(folder, day, result, indent=2)
        if path.exists() and digest(read(path)) != digest(result):
            raise ValueError("過去の採点結果と再計算が一致しません")
        if observe is not None:
            observe(reg, horizon, market)
        results[horizon] = result
    return reg, results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--save", action="store_true", help="到来済みで照合できた時点だけを保存")
    args = parser.parse_args(argv)
    reg, results = evaluate(root_dir(), team_forward.ledger_path(), args.date.isoformat(),
                            lambda: datetime.now(JST), save=args.save)
    print(reg["date"], "価格比較のみ。手数料・配当・分配金を除く。売買なし")
    for n, record in results.items():
        print(n, "営業日目", record["last"], record["status"])
        if "companies" in record:
            print("1306", f'{record["benchmark_pct"]:+.2f}%')
            for label, item in record["companies"].items():
                print(label, (f'{item["pct"]:+.2f}%　対1306 {item["difference_pp"]:+.2f}ポイント'
                              if item["status"] == "measured" else "未採点"))
    return int(any(row["status"] in ("partial", "awaiting_data") for row in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
