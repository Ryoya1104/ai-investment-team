"""端末内で仮説を固定し、基準日後の営業日だけを使って一度採点する。"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
from dataclasses import asdict
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .backtest import BENCHMARK_CODE
from .bars import readjust
from .chart_units import restore
from .compare import Costs, WIDTH, compare
from .local_day import JST
from .record_store import save_once
from .rss import load_store
from .sizing import SizingParams

SESSIONS = 60
PATHS = 500
COSTS = Costs(slippage_bps=5)


def digest(value):
    raw = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def fingerprints(market, until):
    if BENCHMARK_CODE not in market or len(market) < 2:
        raise ValueError("比較する株式と1306が必要です")
    days = [b.date for b in market[BENCHMARK_CODE] if b.date <= until]
    if not days or days != sorted(set(days)) or days[-1] != until:
        raise ValueError("基準日の終値または営業日順を確認してください")
    rows = {d: [] for d in days}
    for code, series in sorted(market.items()):
        sample = [b for b in series if b.date <= until]
        if [b.date for b in sample] != days:
            raise ValueError("日足の日付不一致")
        for b in sample:
            if date.fromisoformat(b.date).isoformat() != b.date or b.code != code:
                raise ValueError("日付または銘柄が不正です")
            if not (0 < b.l <= min(b.o, b.c) <= max(b.o, b.c) <= b.h
                    and b.volume > 0 and b.factor > 0 and b.value > 0):
                raise ValueError("日足の銘柄・価格・出来高が不正です")
            rows[b.date].append((code, b.o, b.h, b.l, b.c, b.volume, b.value, b.factor))
    return {d: digest(v) for d, v in rows.items()}


def protocol(market, cutoff):
    history = fingerprints(market, cutoff)
    if len(history) < 80:
        raise ValueError("事前の履歴が不足しています")
    files = Path(__file__).parent.glob("*.py")
    source = {f.name: hashlib.sha256(f.read_text(encoding="utf-8").encode()).hexdigest() for f in files}
    return dict(date=cutoff, stage="research_only", first_sessions=SESSIONS, model=None,
                model_calls=0, python=platform.python_version(), trials=PATHS, seed=1215000, costs=asdict(COSTS),
                sizing=asdict(SizingParams()), symbols=sorted(market), source=source,
                baseline=WIDTH, primary=WIDTH + "・相場条件", metric="median_paired_net_yen",
                dividends=False, history=history)


def calendar_window(rows, cutoff):
    current = date.fromisoformat(cutoff)
    flags = {}
    for row in rows:
        d = date.fromisoformat(row["Date"])
        flag = str(row["HolDiv"])
        if d in flags or flag not in ("0", "1", "2", "3"):
            raise ValueError("カレンダーの重複または区分不正")
        flags[d] = flag
    days = []
    while len(days) < SESSIONS:
        current += timedelta(days=1)
        if current not in flags:
            raise ValueError("営業日カレンダーが不足しています")
        if flags[current] in ("1", "2"):
            days.append(current.isoformat())
    return days


def run(action, root, market, now, calendar=None):
    now = now.astimezone(JST)
    today = now.date().isoformat()
    folder = root / "protocol"
    registered = list(folder.glob("*.json"))
    if action == "freeze":
        if registered:
            raise ValueError("登録済みです。checkで照合してください")
        if now.weekday() >= 5 or now.time() < time(15, 30):
            raise ValueError("平日の引け後に登録してください")
        if any(not s or s[-1].date != today for s in market.values()):
            raise ValueError("当日を末尾とする日足が必要です")
        return save_once(folder, today, protocol(market, today), indent=2)
    if len(registered) != 1:
        raise ValueError("計画を1件だけ登録してください")
    path = registered[0]
    baseline = json.loads(path.read_text(encoding="utf-8"))
    if baseline != protocol(market, path.stem):
        raise ValueError("元の履歴・対象銘柄・検証条件・コードのいずれかが変わりました")
    if action == "check":
        return path
    if action != "score" or calendar is None:
        raise ValueError("採点には取引カレンダーが必要です")
    days = calendar_window(calendar, path.stem)
    if days[-1] > today or (days[-1] == today and now.time() < time(15, 30)):
        raise ValueError("評価期間が終わっていません")
    subset = {c: readjust([b for b in s if b.date <= days[-1]]) for c, s in market.items()}
    history = fingerprints(subset, days[-1])
    if [d for d in history if d > path.stem] != days:
        raise ValueError("日足と営業日カレンダーが一致しません")
    scores = root / "scores"
    if any(p.stem != days[-1] for p in scores.glob("*.json")):
        raise ValueError("異なる採点日で確定済みです")
    report = compare(subset, days[0], days[-1], costs=COSTS, paths=PATHS, loss_study=True)
    result = dict(date=days[-1], protocol=digest(baseline), start=days[0], report=report,
                  inputs={d: history[d] for d in days})
    return save_once(scores, days[-1], result, indent=2)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("freeze", "check", "score"))
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--calendar", type=Path)
    args = ap.parse_args(argv)
    try:
        if any((args.root / "daily").glob("*.csv")):
            raise ValueError("日次CSVとの混在はできません")
        data, report = load_store(args.root, value_scale=1000)
        if report.errors or report.refetch:
            raise ValueError("入力の再確認が必要です")
        splits = args.root / "splits.csv"
        if splits.exists():
            data = restore(data, splits)
        calendar = json.loads(args.calendar.read_text(encoding="utf-8-sig")) if args.calendar else None
        print(run(args.action, args.root, data, datetime.now(JST), calendar))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
