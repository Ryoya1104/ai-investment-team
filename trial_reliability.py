"""登録済み試験の日別の完了記録を点検する。取得・登録・採点・書き込みは行わない。"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import date, datetime, time
from pathlib import Path

from swing.forward import JST, calendar_window
from trial_audit import ISSUES, inspect, pending_status, read_attempt
from trial_feed import checked


def slot_history(attempts, day, now):
    """開始時刻で区分し、同じ時間帯の再実行も順番どおりに残す。"""
    slots = {"16:30": [], "20:30": [], "other": []}
    for started, state in attempts:
        clock = started.time()
        key = clock.strftime("%H:30") if clock.hour in (16, 20) and 30 <= clock.minute < 45 else "other"
        slots[key].append(state)
    for hour in (16, 20):
        key = f"{hour}:30"
        if not slots[key]:
            waiting = day == now.date().isoformat() and now.time() < time(hour, 45)
            slots[key].append("pending" if waiting else "absent")
    return slots


def daily(root, day, now, expected, saved, complete_possible):
    files = sorted((root / "logs").glob(day + "_*.json"))
    try:
        attempts = [read_attempt(path, day, now, expected) for path in files]
    except (OSError, TypeError, ValueError, KeyError, OverflowError):
        return dict(date=day, status="invalid", attempt="invalid", saved=saved, slots=None)
    started, last = attempts[-1] if attempts else (None, "absent")
    successes = [i for i, (_, state) in enumerate(attempts) if state == "complete"]
    if successes and not complete_possible:
        status = "invalid"
    elif last == "running":
        status = "pending"
    elif last == "complete":
        first = successes[0]
        if first:
            status = "retry_success"
        elif attempts[first][0].time() >= time(16, 45):
            status = "late_success"
        else:
            status = "first_success"
    elif day == now.date().isoformat() and not saved and pending_status(now, started) != "missing":
        status = "pending"
    else:
        status = "unconfirmed" if saved else "missing"
    return dict(date=day, status=status, attempt=last, saved=saved,
                slots=slot_history(attempts, day, now))


def recovery(days, current, counts, now):
    """登録時の標準時刻で、未保存の日足を補える機会だけを示す。"""
    today = now.date().isoformat()
    missing = current["missing"]
    result = dict(missing=missing, next_slot_jst=None)
    if counts["invalid"] or current["status"] in {"invalid", "unscored", "unconfirmed"}:
        return dict(result, state="review")
    if current["status"] == "checking":
        return dict(result, state="running")
    if not missing:
        return dict(result, state="not_needed")
    # タスクは平日に限り、取得は登録した営業日に限る。現在進行中の枠は予告しない。
    targets = [day for day in days if day >= today and date.fromisoformat(day).weekday() < 5]
    result["next_slot_jst"] = next((
        f"{day}T{slot}+09:00" for day in targets for slot in ("16:30", "20:30")
        if day > today or now.time() < time.fromisoformat(slot)
    ), None)
    if today in targets and now.time() >= time(16) and (
            today != days[-1] or now.time() < time(23, 59)):
        return dict(result, state="available")
    return dict(result, state="waiting" if result["next_slot_jst"] else "ended")


def summarize(root, plan_sha, calendar_sha, now):
    now = now.astimezone(JST)
    current = inspect(root, plan_sha, calendar_sha, now)
    plan, = (root / "protocol").glob("*.json")
    cutoff = checked(plan, plan_sha)["date"]
    days = calendar_window(checked(root / "calendar.json", calendar_sha), cutoff)
    rows = []
    gap = False
    for n, day in enumerate(days[:current["expected"]], 1):
        saved = day not in current["missing"]
        gap = gap or not saved
        expected = dict(expected=n, saved=n, missing=[], end=days[-1], scored=n == len(days))
        complete_possible = not gap and (not expected["scored"] or current["scored"])
        rows.append(daily(root, day, now, expected, saved, complete_possible))
    counts = Counter(r["status"] for r in rows)
    issues = current["status"] in ISSUES or bool(counts.keys() & {"invalid", "unconfirmed", "missing"})
    return dict(status="review" if issues else "ok", latest=current["status"],
                saved=current["saved"], counts=dict(counts), days=rows,
                recovery=recovery(days, current, counts, now))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plan-sha", required=True)
    parser.add_argument("--calendar-sha", required=True)
    args = parser.parse_args(argv)
    try:
        result = summarize(args.root, args.plan_sha, args.calendar_sha, datetime.now(JST))
    except (OSError, TypeError, ValueError, KeyError, OverflowError):
        result = dict(status="invalid")
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] != "ok")


if __name__ == "__main__":
    raise SystemExit(main())
