"""取引カレンダーに対する起動、完了、実際の取得時刻を別々に点検する。通信なし。"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import light_fins
from light_fins import local, stamp_id
from light_roster import read_snapshot
from light_windows import root_dir
from swing.forward import JST

# 各予定から次の予定までの最初の起動を観測。翌朝の点検は翌日16:45で閉じる。
SLOTS = ("16:45", "18:15", "20:15", "翌0:45", "翌7:15")
OFFSETS = ((0, 16, 45), (0, 18, 15), (0, 20, 15), (1, 0, 45), (1, 7, 15), (1, 16, 45))


def bounds(day):
    d = date.fromisoformat(day)
    return [datetime.combine(d + timedelta(days=n), time(h, m), JST) for n, h, m in OFFSETS]


def records(root, limit):
    days = set()
    logs = []
    starts = sorted((root / "runs").glob("*/start/*.json"))
    for path in starts:
        folder = path.parent.parent
        if folder.name > stamp_id(limit):
            continue
        start, _ = read_snapshot(path, path.stem)
        at = local(datetime.fromisoformat(start["started"]))
        if at.date().isoformat() != path.stem or stamp_id(at) != folder.name or at > limit:
            raise ValueError("起動と記録時刻が一致しません")
        log = {"started": at, "state": "unfinished", "prices": {}}
        logs.append(log)
        saved = folder / path.name
        if not saved.exists():
            continue
        run, _ = read_snapshot(saved, path.stem)
        finished = local(datetime.fromisoformat(run["finished"]))
        if run["started"] != start["started"] or finished < at:
            raise ValueError("実行の開始・終了が一致しません")
        if finished > limit:
            continue
        prices = [e for e in run.get("events", []) if e["kind"] == "prices"]
        prices_by_day = {e["date"]: e for e in prices}
        targets = run.get("target_days", sorted(prices_by_day))
        if (len(prices_by_day) != len(prices) or targets != sorted(set(targets)) or len(targets) > 20
                or not set(prices_by_day) <= set(targets)):
            raise ValueError("営業日と日足の記録が一致しません")
        for day in targets:
            if date.fromisoformat(day).isoformat() != day or finished < bounds(day)[0]:
                raise ValueError("起動より後の営業日が含まれています")
        days.update(targets)
        state = "error" if run["status"] == "error" else "complete"
        log.update(state=state, prices=prices_by_day, finished=finished)
    return sorted(days, reverse=True), logs


def window(start, stop, logs, limit):
    if limit < start:
        return {"state": "future"}
    attempts = [r for r in logs if start <= r["started"] < stop]
    if not logs or start + timedelta(minutes=1) <= logs[0]["started"]:
        return {"state": "before"}
    if not attempts:
        return {"state": "missing" if limit >= stop else "waiting"}
    first = attempts[0]
    delay = int((first["started"] - start).total_seconds() // 60)
    state = "same_minute" if delay == 0 else "delayed"
    outcome = first["state"]
    if outcome != "complete" and any(a["state"] == "complete" for a in attempts[1:]):
        outcome = "recovered"
    return dict(state=state, delay=delay, outcome=outcome, started=first["started"].isoformat())


def prices(day, logs):
    older = False
    for run in logs:
        event = run["prices"].get(day)
        if not event:
            continue
        if event.get("first_collection") or event["status"] == "received":
            at = local(datetime.fromisoformat(event["checked"]))
            if (not run["started"] <= at <= run["finished"]
                    or bool(event["later_day"]) != (day < at.date().isoformat())):
                raise ValueError("日足の取得日時を確認してください")
            return dict(state="later" if event["later_day"] else "same_day", checked=at.isoformat())
        if event["status"] in ("history_shortfall", "saved"):
            older = True
    return dict(state="unknown" if older else "unconfirmed")


def receipt(root, day, slot, limit):
    start = datetime.combine(date.fromisoformat(day), time(18), JST)
    switch = start + timedelta(hours=6, minutes=30)
    if slot == "overnight":
        start = switch
    else:
        limit = min(limit, switch - timedelta(microseconds=1))
    if limit < start:
        return {"state": "future"}
    saved = light_fins.as_of(root, day, limit)
    if saved and saved["slot"] == slot and saved["status"] == "observed":
        received = local(datetime.fromisoformat(saved["received"]))
        return dict(state="later" if received >= bounds(day)[-1] else "observed",
                    received=saved["received"])
    attempt = light_fins.latest_failure(root, day, limit)
    if attempt and local(datetime.fromisoformat(attempt["received"])) >= start:
        return {"state": attempt["reason"]}
    return {"state": "unconfirmed"}


def mornings(root, days, logs, limit):
    """後日回収した資料で朝までにそろった日を水増ししない。"""
    counts = dict(ready=0, later=0, unknown=0, incomplete=0)
    if not logs:
        return counts
    for day in days:
        start = bounds(day)[0]
        morning = start.replace(hour=7, minute=30) + timedelta(days=1)
        if morning > limit or logs[0]["started"] >= start + timedelta(minutes=1):
            continue
        if sum(counts.values()) == 20:
            break
        finished = [r for r in logs if "finished" in r and r["finished"] <= morning]
        early = prices(day, finished)
        later = prices(day, logs)
        evening = receipt(root, day, "evening", morning)
        night = receipt(root, day, "overnight", morning)
        if evening["state"] == "observed" and night["state"] == "observed" and "checked" in early:
            counts["ready"] += 1
        elif evening["state"] == "observed" and "checked" in later and (
                receipt(root, day, "overnight", limit)["state"] in {"observed", "later"}):
            counts["later"] += 1
        elif later["state"] == "unknown":
            counts["unknown"] += 1
        else:
            counts["incomplete"] += 1
    return counts


def progress(data):
    row = data["mornings"]
    return (f'翌朝7時30分までの取得点検　{sum(row.values())} / 20営業日　'
            f'日足・夕方・夜間がそろった日 {row["ready"]}日、期限後に回収 {row["later"]}日、'
            f'日足の時刻不明 {row["unknown"]}日、不足 {row["incomplete"]}日')


def inspect(root, cutoff):
    limit = local(cutoff)
    days, logs = records(root, limit)
    rows = []
    for day in days[:20]:
        times = bounds(day)
        slots = [window(start, stop, logs, limit) for start, stop in zip(times, times[1:])]
        rows.append(dict(date=day, slots=slots, prices=prices(day, logs),
                         evening=receipt(root, day, "evening", limit),
                         overnight=receipt(root, day, "overnight", limit)))
    states = [slot["state"] for row in rows for slot in row["slots"]]
    return dict(rows=rows, mornings=mornings(root, days, logs, limit),
                on_time=states.count("same_minute"), late=states.count("delayed"),
                missed=states.count("missing"), first=logs[0]["started"].isoformat() if logs else None)


def label(slot):
    fixed = {"future": "予定前", "before": "記録開始前", "missing": "起動記録なし", "waiting": "起動待ち"}
    if slot["state"] in fixed:
        return fixed[slot["state"]]
    delay = "" if not slot["delay"] else f'（+{slot["delay"]}分）'
    outcome = {"complete": "", "recovered": "・再実行で完了",
               "error": "・エラー", "unfinished": "・完了未確認"}[slot["outcome"]]
    return f'{datetime.fromisoformat(slot["started"]):%H:%M}{delay}{outcome}'


def timing(day, item):
    field = item.get("received", item.get("checked"))
    if not field:
        return {"future": "予定前", "unknown": "時刻不明", "unconfirmed": "未確認",
                "empty": "空応答", "error": "通信失敗", "invalid": "形式不正"}[item["state"]]
    at = local(datetime.fromisoformat(field))
    prefix = "" if at.date().isoformat() == day else f"{at:%m/%d} "
    return prefix + f"{at:%H:%M}" + ("（後日回収）" if item["state"] == "later" else "")


def summary(result):
    return (f"記録のある直近{len(result['rows'])}営業日　予定と同じ分の起動 {result['on_time']}回、"
            f"遅い起動 {result['late']}回、起動記録なし {result['missed']}回")


if __name__ == "__main__":
    data = inspect(root_dir(), datetime.now(JST))
    print(summary(data))
    print(progress(data))
    for row in data["rows"]:
        print(row["date"], "　".join(f"{s}予定 {label(v)}" for s, v in zip(SLOTS, row["slots"])))
        print("　日足・夕方・夜間", "　".join(timing(row["date"], row[k])
                                            for k in ("prices", "evening", "overnight")))
