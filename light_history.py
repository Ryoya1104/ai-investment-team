"""照合済みの一次候補に限り、銘柄別の決算サマリーを受信時刻ごとに保存する。"""
from __future__ import annotations

import argparse
import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta

import light_fins
import light_study
from light_fins import local, stamp_id
from light_roster import read_snapshot
from light_windows import load_client, root_dir
from swing.forward import JST, digest
from swing.record_store import save_once


def check_key(day, code):
    if date.fromisoformat(day).isoformat() != day or not re.fullmatch("[0-9A-Z]{5}", code):
        raise ValueError("対象日または候補コードが不正です")


def candidates(root, day, cutoff):
    _, _, sha = light_study.inputs(root, day)
    study = light_study.read_saved(root, day, sha)
    created = local(datetime.fromisoformat(study["created"]))
    if created.date().isoformat() < day or created > local(cutoff):
        raise ValueError("指定した時点で候補が作成されていません")
    codes = [c["code"] for c in study["candidates"]]
    for code in codes:
        check_key(day, code)
    if len(codes) != len(set(codes)) or not set(study["labels"].values()) <= set(codes):
        raise ValueError("比較研究の候補が一致しません")
    return study


def validate(rows, code, received):
    # 開示の変更や取り消しを残したままにしないよう、取得ごとに全件を検査する。
    days = defaultdict(list)
    seen = set()
    if not isinstance(rows, list) or not rows:
        raise ValueError("銘柄別の決算が未確認です")
    for row in rows:
        day = row["DiscDate"]
        if (row["Code"] != code or date.fromisoformat(day).isoformat() != day
                or row["DiscNo"] in seen or not isinstance(row["DocType"], str)
                or not row["DocType"].strip()):
            raise ValueError("銘柄別の開示情報が不正です")
        days[day].append(row)
        seen.add(row["DiscNo"])
    for day, items in days.items():
        light_fins.validate(items, day, received)


def capture(client, root, day, code, *, clock):
    return capture_code(client, root, day, code, clock, "fins-history", "/fins/summary", validate)


def capture_code(client, root, day, code, clock, directory, endpoint, validator):
    check_key(day, code)
    start = local(clock())
    if start.date().isoformat() < day:
        raise ValueError("候補日より前には取得できません")
    try:
        rows = client._get(endpoint, {"code": code})
    except (OSError, RuntimeError, ValueError, TypeError, KeyError):
        rows, status = [], "error"
    else:
        status = "empty" if rows == [] else "observed"
    received = local(clock())
    if received < start:
        raise ValueError("受信時刻が逆転しました")
    if status == "observed":
        try:
            validator(rows, code, received)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            rows, status = [], "invalid"
    data = dict(date=day, code=code, started=start.isoformat(), received=received.isoformat(),
                status=status, rows=rows)
    folder = root / directory / day / code / stamp_id(received)
    save_once(folder, day, dict(data, checksum=digest(data)), indent=None)
    return data


def as_of(root, day, code, cutoff):
    return stored_code(root, day, code, cutoff, "fins-history", validate)


def stored_code(root, day, code, cutoff, directory, validator):
    check_key(day, code)
    limit = local(cutoff)
    folder = root / directory / day / code
    path = max((p for p in folder.glob(f"*/{day}.json") if p.parent.name <= stamp_id(limit)),
               default=None)
    if path is None:
        return None
    data, _ = read_snapshot(path, day)
    if data.pop("checksum") != digest(data) or data["code"] != code:
        raise ValueError("保存済みの決算履歴が一致しません")
    received = local(datetime.fromisoformat(data["received"]))
    started = local(datetime.fromisoformat(data["started"]))
    if (started.date().isoformat() < day or not started <= received <= limit
            or stamp_id(received) != path.parent.name):
        raise ValueError("決算履歴の取得時刻が一致しません")
    if data["status"] == "observed":
        validator(data["rows"], code, received)
    elif data["status"] not in {"empty", "error", "invalid"} or data["rows"] != []:
        raise ValueError("取得状況が不正です")
    return data


def context(root, study, cutoff):
    """前の更新帯の版を最新とみなさず、再照合すべき最小の取得開始時刻を決める。"""
    day, limit = study["date"], local(cutoff)
    first = local(datetime.fromisoformat(study["created"]))
    evening = datetime.combine(date.fromisoformat(day), time(18), JST)
    overnight = evening + timedelta(hours=6, minutes=30)
    slot = "prices"
    if limit >= evening:
        slot = "overnight" if limit >= overnight else "evening"
        first = max(first, overnight if slot == "overnight" else evening)
    daily = light_fins.as_of(root, day, limit)
    if daily and daily["status"] == "observed":
        first = max(first, local(datetime.fromisoformat(daily["received"])))
    return first, slot, daily


def lookup(root, day, code, cutoff, first):
    data = as_of(root, day, code, cutoff)
    if data is None or local(datetime.fromisoformat(data["started"])) < first:
        return None
    return data


def refresh(client, root, day, *, clock, can_request=lambda: True):
    start = local(clock())
    study = candidates(root, day, start)
    first, _, _ = context(root, study, start)
    statuses = {}
    for item in study["candidates"]:
        code = item["code"]
        data = lookup(root, day, code, start, first)
        if not data or data["status"] != "observed":
            if not can_request():
                statuses[code] = "pending"
                continue
            data = capture(client, root, day, code, clock=clock)
        statuses[code] = data["status"]
    return statuses


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fetch", action="store_true")
    mode.add_argument("--as-of", type=datetime.fromisoformat)
    args = parser.parse_args(argv)
    root, day = root_dir(), args.date.isoformat()
    clock = lambda: datetime.now(JST)
    if args.fetch:
        statuses = refresh(load_client(), root, day, clock=clock)
    else:
        study = candidates(root, day, args.as_of)
        first, _, _ = context(root, study, args.as_of)
        statuses = {}
        for item in study["candidates"]:
            code = item["code"]
            data = lookup(root, day, code, args.as_of, first)
            statuses[code] = data["status"] if data else "pending"
    done = sum(s == "observed" for s in statuses.values())
    print(f"{day}　銘柄別の開示履歴　取得済み {done}社 / 候補 {len(statuses)}社")
    return int(done != len(statuses))


if __name__ == "__main__":
    raise SystemExit(main())
