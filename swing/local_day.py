"""引け後のRSSを検査して端末内で分析資料を作る。API・発注機能は使わない。"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import time
import uuid
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .backtest import BENCHMARK_CODE
from .daily import plan_day
from .rss import DAILY_COLUMNS, _read_csv, load_store, to5
from .screen import ScreenParams
from .synthetic import make_market

JST = timezone(timedelta(hours=9))


def inspect_day(root: Path, now: datetime, scale: int):
    now = now.astimezone(JST)
    day = now.date().isoformat()
    if now.weekday() >= 5 or (now.hour, now.minute) < (15, 30):
        raise ValueError("平日の引け後だけ実行できます")
    if scale not in (1, 1000):
        raise ValueError("売買代金の単位を確認してください")
    master = _read_csv(root / "meta" / "codes.csv", ("code",))
    expected = {to5(row["code"]) for row in master} | {BENCHMARK_CODE}
    rows = _read_csv(root / "daily" / f"{day}.csv", DAILY_COLUMNS + ("source_date",))
    seen, valid = set(), {}
    for row in rows:
        code = to5(row["code"])
        if row["date"] != day or code in seen or code not in expected:
            raise ValueError("当日CSVの日付・重複・銘柄コードが不正です")
        seen.add(code)
        if not any(row[k] for k in ("open", "high", "low", "close", "volume", "value")):
            continue
        if row["source_date"] != day:
            raise ValueError("RSSの日付が当日と異なります")
        o, h, l, c, v, amount = (float(row[k]) for k in ("open", "high", "low", "close", "volume", "value"))
        if not all(math.isfinite(x) and x > 0 for x in (o, h, l, c, v, amount)):
            raise ValueError("価格・出来高・売買代金に無効な値があります")
        if not (l <= min(o, c) <= max(o, c) <= h):
            raise ValueError("日足の価格範囲が不正です")
        if not l * v - scale <= amount * scale <= h * v + scale:
            raise ValueError("売買代金の単位または価格と出来高を確認してください")
        valid[code] = (o, h, l, c, v)
    if seen != expected or BENCHMARK_CODE not in valid or len(valid) < 0.9 * len(expected):
        raise ValueError("マスターと当日ファイルの不一致、基準ETF欠損または取得不足")
    market, report = load_store(root, value_scale=scale)
    if report.errors or report.refetch or report.days[-1:] != [day]:
        raise ValueError("日足が古いか再取得が必要です。前日分は代用しません")
    for code, values in valid.items():
        latest = market[code][-1]
        if (latest.o, latest.h, latest.l, latest.c, latest.volume) != values:
            raise ValueError("当日値とまとめ取りの値が不一致です")
    need = ScreenParams().min_history
    usable = {code: market[code] for code in sorted(valid) if code in market
              and market[code][-1].date == day and len(market[code]) >= need}
    if BENCHMARK_CODE not in usable or len(usable) < 0.9 * len(valid):
        raise ValueError("履歴不足です。過去の日足を取り直してください")
    return usable, day, len(expected)


def prepare(market, day, expected):
    plan = plan_day(market, day, cap=5)
    return {"date": day, "stage": "research_only", "expected": expected,
            "usable": len(market), "record": asdict(plan.record),
            "tasks": [{"label": t.label, "code": t.code, "ai": t.ai, "prompt": t.prompt}
                      for t in plan.tasks]}


def _publish(tmp, path):
    # Windowsのrenameは既存ファイルがあれば失敗する。POSIXではlinkで上書きを防ぐ。
    if os.name == "nt":
        tmp.rename(path)
    else:
        os.link(tmp, path)


def save(root, result):
    path = root / "research" / (result["date"] + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
    tmp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(body, encoding="utf-8")
        try:
            _publish(tmp, path)
        except FileExistsError:
            if path.read_text(encoding="utf-8") != body:
                raise ValueError("同日の結果が異なります。既存の記録を保持します")
    finally:
        tmp.unlink(missing_ok=True)
    return path


def run_local(root, scale, wait_minutes=0, *, clock=lambda: datetime.now(JST), pause=time.sleep):
    """待機は当日のみ。状態の差し替えは書き込み終了後に行う。"""
    start = clock().astimezone(JST)
    day = start.date().isoformat()
    deadline = start + timedelta(minutes=wait_minutes)
    path = root / "daily" / f"{day}.csv"
    status = root / "status" / f"{day}.json"
    status.parent.mkdir(parents=True, exist_ok=True)

    def mark(state, **extra):
        data = dict(date=day, state=state, updated=clock().astimezone(JST).isoformat(), **extra)
        tmp = status.with_suffix(f".{uuid.uuid4().hex}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(status)

    try:
        if scale not in (1, 1000) or not 0 <= wait_minutes <= 1440:
            raise ValueError("売買代金の単位または待機時間が不正です")
        if start.weekday() >= 5 or (start.hour, start.minute) < (15, 30):
            raise ValueError("平日の引け後だけ実行できます")
        mark("waiting")
        failed_version = None
        last_error = None
        while True:
            now = clock().astimezone(JST)
            if now.date() != start.date():
                raise ValueError("日付が変わりました")
            remaining = (deadline - now).total_seconds()
            if not path.is_file():
                if remaining <= 0:
                    mark("missing")
                    return None
                failed_version = None
            else:
                try:
                    stat = path.stat()
                    version = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
                    if version != failed_version:
                        mark("checking")
                        if remaining > 0:
                            pause(min(1, remaining))
                        now = clock().astimezone(JST)
                        if now.date() != start.date():
                            raise ValueError("日付が変わりました")
                        inputs = inspect_day(root, now, scale)
                        after = path.stat()
                        if version == (after.st_ino, after.st_size, after.st_mtime_ns):
                            break
                        last_error = ValueError("CSVが更新中です。完了後に再実行してください")
                except OSError as exc:
                    last_error = exc
                    failed_version = None
                except (ValueError, TypeError, csv.Error) as exc:
                    if now.date() != start.date():
                        raise
                    last_error = exc
                    failed_version = version
                remaining = (deadline - clock().astimezone(JST)).total_seconds()
                if remaining <= 0:
                    raise last_error
                mark("waiting", reason=str(last_error))
            pause(min(5, remaining))
        result = prepare(*inputs)
        if clock().astimezone(JST).date() != start.date():
            raise ValueError("日付が変わりました")
        saved = save(root, result)
        n = len(result["record"]["candidates"])
        mark("ready" if n else "no_candidates", candidates=n, tasks=len(result["tasks"]),
             usable=result["usable"], expected=result["expected"])
        return saved, result
    except (OSError, ValueError, TypeError, csv.Error) as exc:
        mark("blocked", reason=str(exc))
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--root", type=Path)
    src.add_argument("--demo", action="store_true")
    parser.add_argument("--value-scale", type=int, choices=(1, 1000))
    parser.add_argument("--wait-minutes", type=int, default=0)
    args = parser.parse_args(argv)
    if args.demo:
        market = make_market(seed=5)
        day, expected = market[BENCHMARK_CODE][-1].date, len(market)
        print("架空データで動作確認")
        result = prepare(market, day, expected)
    else:
        try:
            output = run_local(args.root, args.value_scale, args.wait_minutes)
            if output is None:
                parser.error("当日分のCSVが届きませんでした")
            path, result = output
            print(path)
        except (OSError, ValueError, TypeError, csv.Error) as exc:
            parser.error(f"資料作成を停止：{exc}")
    print(f"{result['date']} 日足 {result['usable']}/{result['expected']} 件（ETF含む）、候補 {len(result['record']['candidates'])} 件、"
          f"分析用資料 {len(result['tasks'])} 件。外部送信・注文なし")


if __name__ == "__main__":
    main()
