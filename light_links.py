"""照合済みの日足候補と、その確認時点の決算を組にして端末内に固定する。通信なし。"""
from __future__ import annotations

import argparse
from datetime import date, datetime

import light_fins
import light_history
from light_fins import local, stamp_id
from light_results import document, release, summarize
from light_roster import read_snapshot
from light_windows import root_dir
from swing.forward import JST, digest
from swing.record_store import save_once


def daily_info(root, day, at, daily):
    if daily:
        return dict(status=daily["status"], received=daily["received"], sha256=digest(daily),
                    count=len(daily["rows"]) if daily["status"] == "observed" else None)
    attempt = light_fins.latest_failure(root, day, at)
    if attempt:
        return dict(status=attempt["reason"], received=attempt["received"], sha256=digest(attempt),
                    count=None)
    return dict(status="pending", received=None, sha256=None, count=None)


def link(root, day, at, first, code, today):
    if today and any(not isinstance(r.get("DocType"), str) or not r["DocType"].strip() for r in today):
        return dict(code=code, status="conflict", disclosures=None)
    info = dict(code=code, disclosures=None if today is None else [document(r) for r in today])
    source = light_history.lookup(root, day, code, at, first)
    if source is None:
        return dict(info, status="pending")
    info.update(received=source["received"], sha256=digest(source))
    if source["status"] != "observed":
        return dict(info, status=source["status"])
    # 翌日に取り直した場合も対象日までの公表分に限る。情報の入手時刻は実際の受信時刻。
    history = [r for r in source["rows"] if r["DiscDate"] <= day]
    disclosed = [r for r in history if r["DiscDate"] == day]
    if today is not None and {r["DiscNo"]: r for r in today} != {r["DiscNo"]: r for r in disclosed}:
        return dict(info, status="conflict")
    result = summarize(history)
    if result["status"] == "linked":
        # 予想修正などが直近実績と同時刻以降に出た場合も別の資料として残す。
        current = result["current"]
        result["subsequent"] = [document(r) for r in sorted(history, key=release)
                                if r["DiscNo"] != current["DiscNo"] and release(r) >= release(current)]
    return dict(info, **result)


def build(root, day, cutoff):
    at = local(cutoff)
    study = light_history.candidates(root, day, at)
    first, slot, daily = light_history.context(root, study, at)
    day_info = daily_info(root, day, at, daily)
    entries = []
    for candidate in study["candidates"]:
        code = candidate["code"]
        today = None
        if day_info["status"] == "observed":
            today = [r for r in daily["rows"] if r["Code"] == code]
        entries.append(link(root, day, at, first, code, today))
    return dict(date=day, reviewed=at.isoformat(), slot=slot, stage="comparison_only", schema=1,
                study_sha256=digest(study), created=study["created"], daily=day_info,
                entries=entries, model_calls=0)


def freeze(root, day, clock):
    record = build(root, day, clock())
    folder = root / "links" / day / stamp_id(datetime.fromisoformat(record["reviewed"]))
    save_once(folder, day, dict(record, checksum=digest(record)), indent=2)
    return record


def read(root, day, reviewed, sha):
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("対象日が不正です")
    at = local(datetime.fromisoformat(reviewed))
    path = root / "links" / day / stamp_id(at) / f"{day}.json"
    record, _ = read_snapshot(path, day)
    if (record.pop("checksum") != sha or digest(record) != sha
            or digest(build(root, day, at)) != sha):
        raise ValueError("候補・決算の参照元または確認記録が変わりました")
    return record


def describe(record):
    entries = record["entries"]
    linked = sum(c["status"] == "linked" for c in entries)
    compared = sum(c.get("comparison") == "matched" for c in entries)
    hits = sum(bool(e["disclosures"]) for e in entries)
    known = record["daily"]["status"] == "observed" and all(e["disclosures"] is not None for e in entries)
    same_day = f"{hits}社" if known else "未確認"
    return (f"{record['date']} 決算照合　候補 {len(entries)}社　直近実績 {linked}社　"
            f"前年同期が一致 {compared}社　当日開示あり {same_day}\n確認時刻 {record['reviewed']}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--as-of", type=datetime.fromisoformat)
    args = parser.parse_args(argv)
    day = args.date.isoformat()
    data = (freeze(root_dir(), day, lambda: datetime.now(JST)) if args.record
            else build(root_dir(), day, args.as_of))
    print(describe(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
