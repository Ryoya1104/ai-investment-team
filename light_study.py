"""Lightの照合済み日足を使う、通常の研究資料と分けた候補比較。外部通信なし。"""
from __future__ import annotations

import argparse
import hashlib
from dataclasses import asdict
from datetime import date, datetime

import light_day
from light_roster import read_snapshot
from light_windows import root_dir
from swing.daily import plan_day
from swing.forward import digest
from swing.local_day import JST
from swing.record_store import save_once
from swing.screen import ScreenParams
from swing.universe import stock_codes

CAP = 5


def inputs(root, day):
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("日付を確認してください")
    name = day + ".json"
    audit, sha = read_snapshot(root / "audit" / name, day)
    coverage, cov_sha = read_snapshot(root / "coverage" / name, day)
    if (audit["status"] != "checked" or audit["unresolved"] or audit["missing_listed"]
            or audit["sessions"] != light_day.HISTORY or audit["coverage_sha256"] != cov_sha.hex()
            or any(audit[k] != coverage[k] for k in ("usable", "expected"))):
        raise ValueError("日足の照合が未完了です")
    empty = {c for gap in coverage["gaps"].values() for c in gap["no_trade"]}
    absent = {c for gap in coverage["gaps"].values() for c in gap["absent"]}
    if (empty != set(audit["no_trade"]) or absent != set(audit["outside_roster"])
            or len(empty | absent) != audit["expected"] - audit["usable"]):
        raise ValueError("除外理由が元の検査と一致しません")
    return audit, coverage, sha.hex()


def market(root, day, audit, coverage):
    days = sorted(p.stem for p in (root / "bars").glob("*.json") if audit["start"] <= p.stem <= day)
    if len(days) != light_day.HISTORY or days[0] != audit["start"] or days[-1] != day:
        raise ValueError("営業日の範囲が一致しません")
    benchmark = light_day.BENCHMARK_CODE
    excluded = set(audit["no_trade"]) | set(audit["outside_roster"])
    prices = hashlib.sha256()
    rosters = hashlib.sha256()
    bars = []
    for d in reversed(days):
        path = root / "master" / f"{d}.json"
        if not path.exists():
            path = root / "roster" / path.name
        listing, sha = read_snapshot(path, d)
        rosters.update(sha)
        listed = light_day.index_rows(listing["rows"], d)
        stocks = stock_codes(listing["rows"])
        if d == day:
            universe = stocks | {benchmark}
            complete = universe - excluded
            if (coverage["master_sha256"] != sha.hex() or len(universe) != audit["expected"]
                    or not excluded <= universe or len(complete) != audit["usable"]
                    or benchmark not in complete or len(complete) < 2):
                raise ValueError("対象銘柄が一致しません")
            names = {c: listed[c].get("CoName", "") for c in complete}
            codes = sorted(complete)
        quotes, sha = read_snapshot(root / "bars" / f"{d}.json", d)
        prices.update(sha)
        rows = light_day.index_rows(quotes["rows"], d)
        if not stocks <= rows.keys() or not complete <= listed.keys() or not complete <= rows.keys():
            raise ValueError("上場一覧または日足の行が不足しています")
        for code in codes:
            bar = light_day.checked_bar(rows[code])
            if bar is None:
                raise ValueError("対象に約定なしの日が含まれます")
            bars.append(bar)
    if prices.hexdigest() != coverage["prices_sha256"] or rosters.hexdigest() != audit["roster_sha256"]:
        raise ValueError("履歴検査後に日足または上場一覧が変わっています")
    return light_day.group_by_code(bars), names


def read_saved(root, day, sha):
    saved, _ = read_snapshot(root / "study" / f"{day}.json", day)
    checksum = saved.pop("checksum")
    if (digest(saved) != checksum or saved["audit_sha256"] != sha
            or saved["stage"] != "comparison_only"):
        raise ValueError("保存済みの比較資料と一致しません")
    return saved


def prepare(root, day, clock):
    audit, coverage, sha = inputs(root, day)
    path = root / "study" / f"{day}.json"
    if path.exists():
        return read_saved(root, day, sha)
    series, names = market(root, day, audit, coverage)
    params = ScreenParams()
    plan = plan_day(series, day, p=params, cap=CAP)
    selected = set(plan.labels.values())
    candidates = [dict(code=c.code, name=names[c.code], viewpoints=c.viewpoints,
                       dev_sma=c.dev_sma, selected=c.code in selected)
                  for c in plan.record.candidates]
    result = dict(date=day, created=clock().astimezone(JST).isoformat(), stage="comparison_only",
                  audit_sha256=sha, sessions=audit["sessions"], usable=audit["usable"],
                  expected=audit["expected"], screen=asdict(params), cap=CAP, model_calls=0,
                  candidates=candidates, labels=plan.labels, tasks=[asdict(t) for t in plan.tasks],
                  insufficient=[asdict(v) for v in plan.record.verdicts])
    save_once(path.parent, day, dict(result, checksum=digest(result)), indent=2)
    return result


def describe(result):
    rows = result["candidates"]
    trend = sum("trend" in c["viewpoints"] for c in rows)
    breakout = sum("breakout" in c["viewpoints"] for c in rows)
    return (f"比較研究 {result['date']}　対象株式 {result['usable'] - 1:,}社　"
            f"一次候補 {len(rows)}社（トレンド {trend}、高値突破 {breakout}、重複あり）\n"
            f"資料対象 {len(result['labels'])}社　担当別資料 {len(result['tasks'])}件　"
            "AI送信・発注なし")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    print(describe(prepare(root_dir(), args.date.isoformat(), lambda: datetime.now(JST))))
