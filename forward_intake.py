"""登録済みの試験に引け後のチャートを追加する。実口座への接続なし。"""
from __future__ import annotations

import argparse
import csv
import json
import math
from datetime import date, datetime, time
from pathlib import Path

from swing.bars import Bar
from swing.chart_units import restore
from swing.forward import JST, calendar_window, digest, run
from swing.record_store import save_once
from swing.rss import BACKFILL_COLUMNS, load_store, to5


def valid(values):
    if not isinstance(values, list) or len(values) != 5:
        return False
    if not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in values):
        return False
    o, h, l, c, v = values
    return l <= min(o, c) <= max(o, c) <= h and math.isfinite(c * v)


def chart_rows(path, cutoff, due, symbols):
    days = {d: {} for d in [cutoff, *due]}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if rows.fieldnames != list(BACKFILL_COLUMNS):
            raise ValueError("チャートの列が違います")
        for r in rows:
            d, code = r["date"], to5(r["code"])
            if None in r or code not in symbols or date.fromisoformat(d).isoformat() != d:
                raise ValueError("対象外銘柄または日付・列の不備")
            if d < cutoff:
                continue
            if d not in days or code in days[d]:
                raise ValueError("未確定日・対象外の日付または重複")
            values = [float(r[k]) for k in BACKFILL_COLUMNS[2:]]
            if not valid(values):
                raise ValueError("価格または出来高の異常")
            days[d][code] = values
    if any(row.keys() != symbols for row in days.values()):
        raise ValueError("基準日から必要な日足がそろっていません")
    return {d: dict(sorted(row.items())) for d, row in days.items()}


def load_trial(root, calendar, now):
    if any((root / "daily").glob("*.csv")):
        raise ValueError("通常の日次CSVと混在しています")
    market, status = load_store(root, value_scale=1000)
    if status.errors or status.refetch:
        raise ValueError("元の履歴の確認が必要です")
    if (root / "splits.csv").exists():
        market = restore(market, root / "splits.csv")
    plan = run("check", root, market, now)
    if any(series[-1].date != plan.stem for series in market.values()):
        raise ValueError("元の履歴の末尾が変わっています")
    days = calendar_window(calendar, plan.stem)
    local = now.astimezone(JST)
    today = local.date().isoformat()
    due = [d for d in days if d < today or (d == today and local.time() >= time(15, 30))]
    return plan, market, days, due


def stored_sessions(root, plan, days, due, symbols):
    """点検と取り込みで同じ日付・銘柄・試験の照合を使う。書き込みはしない。"""
    key = digest([json.loads(plan.read_text(encoding="utf-8")), days])
    existing = {}
    for path in sorted((root / "sessions").glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        row = payload["bars"]
        if (path.stem not in due or payload["date"] != path.stem or payload["trial"] != key
                or not isinstance(row, dict) or row.keys() != symbols or not all(map(valid, row.values()))
                or payload["checksum"] != digest([path.stem, key, row])):
            raise ValueError("保存済みの日足または試験条件に差異があります")
        existing[path.stem] = row
    return key, existing


def append_sessions(market, days, existing):
    for d in days:
        for code, (o, h, l, c, v) in existing[d].items():
            market[code].append(Bar(d, code, o, h, l, c, v, c * v, o, h, l, c, v))


def intake(root, calendar, now, chart=None):
    plan, market, days, due = load_trial(root, calendar, now)
    symbols = set(market)
    key, existing = stored_sessions(root, plan, days, due, symbols)
    if chart is not None:
        local = now.astimezone(JST)
        if not due or local.time() < time(15, 30):
            raise ValueError("引け後に取得してください")
        fresh = chart_rows(chart, plan.stem, due, symbols)
        previous = {}
        for code, series in market.items():
            b = series[-1]
            previous[code] = [b.o, b.h, b.l, b.c, b.volume]
        if fresh.pop(plan.stem) != previous or any(fresh[d] != r for d, r in existing.items()):
            raise ValueError("過去の日足が変わりました。分割・訂正を確認してください")
        for d, row in fresh.items():
            same = sum(row[c] == previous[c] for c in symbols)
            if same >= len(symbols) * 0.9:
                raise ValueError("前営業日の値の再送が疑われます")
            previous = row
        for d, row in fresh.items():
            if d not in existing:
                save_once(root / "sessions", d,
                          dict(date=d, trial=key, bars=row, checksum=digest([d, key, row])), indent=2)
        existing = fresh
    missing = [d for d in due if d not in existing]
    state = dict(expected=len(due), saved=len(existing), missing=missing, end=days[-1], scored=False)
    if len(existing) == len(days):
        append_sessions(market, days, existing)
        run("score", root, market, now, calendar)
        state["scored"] = True
    return state


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--calendar", type=Path, required=True)
    ap.add_argument("--chart", type=Path)
    args = ap.parse_args(argv)
    try:
        cal = json.loads(args.calendar.read_text(encoding="utf-8-sig"))
        result = intake(args.root, cal, datetime.now(JST), args.chart)
    except (ValueError, KeyError, OSError, TypeError, OverflowError) as exc:
        ap.error(str(exc))
    print(json.dumps(result))
    return int(bool(result["missing"]))


if __name__ == "__main__":
    raise SystemExit(main())
