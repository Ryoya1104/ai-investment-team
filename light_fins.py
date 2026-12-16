"""Lightの決算を取得完了時刻ごとに記録し、判断時点の版を再現する。"""
from __future__ import annotations

import argparse
import json
import os
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path

from swing.dividends import unique
from swing.forward import JST, digest
from swing.jquants import JQuantsClient
from swing.record_store import save_once


def local(stamp):
    if stamp.utcoffset() is None:
        raise ValueError("タイムゾーンを指定してください")
    return stamp.astimezone(JST)


def phase(day, stamp):
    delta = local(stamp) - datetime.combine(date.fromisoformat(day), time(18), JST)
    if delta < timedelta(0):
        raise ValueError("開示日18時以降に取得してください")
    return "evening" if delta < timedelta(hours=6, minutes=30) else "overnight"


def validate(rows, day, received):
    if not isinstance(rows, list) or not rows:
        raise ValueError("開示情報が未取得または該当なしです")
    seen = set()
    for row in rows:
        number = row["DiscNo"]
        if (row["DiscDate"] != day or not re.fullmatch("[0-9A-Z]{5}", row["Code"])
                or not isinstance(number, str) or not number.strip() or number in seen
                or not re.fullmatch("[0-9]{2}:[0-9]{2}:[0-9]{2}", row["DiscTime"])):
            raise ValueError("決算の日付・時刻・開示番号・銘柄が不正です")
        if datetime.combine(date.fromisoformat(day), time.fromisoformat(row["DiscTime"]), JST) > received:
            raise ValueError("取得より後の開示が含まれています")
        seen.add(number)


def stamp_id(stamp):
    return local(stamp).strftime("%Y%m%dT%H%M%S%f")


def record_failure(root, day, when, reason):
    folder = root / "fins-attempts" / day / stamp_id(when)
    save_once(folder, day, dict(date=day, received=when.isoformat(), reason=reason), indent=2)


def capture(client, root, day, *, clock):
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("開示日はYYYY-MM-DDで指定してください")
    start = local(clock())
    slot = phase(day, start)
    # fins_summary の日付だけのキャッシュを経由すると、夜間も速報のままになる。
    try:
        rows = client._get("/fins/summary", {"date": day})
    except (OSError, RuntimeError, ValueError, TypeError, KeyError):
        record_failure(root, day, local(clock()), "error")
        raise
    received = local(clock())
    if received < start or slot != phase(day, received):
        raise ValueError("取得中に時刻が逆転または更新帯が変わりました。再度取得してください")
    try:
        validate(rows, day, received)
    except (ValueError, TypeError, KeyError, AttributeError):
        record_failure(root, day, received, "empty" if rows == [] else "invalid")
        raise
    data = dict(date=day, received=received.isoformat(), slot=slot, rows=rows)
    folder = root / "fins" / day / stamp_id(received)
    save_once(folder, day, dict(data, checksum=digest(data)), indent=2)
    return data


def latest_failure(root, day, limit):
    folder = root / "fins-attempts" / day
    path = max((p for p in folder.glob(f"*/{day}.json") if p.parent.name <= stamp_id(limit)),
               default=None)
    if path is None:
        return None
    attempt = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if (attempt["date"] != day or attempt["reason"] not in {"error", "invalid", "empty"}
            or stamp_id(datetime.fromisoformat(attempt["received"])) != path.parent.name):
        raise ValueError("再取得の記録が不正です")
    return attempt


def as_of(root, day, cutoff):
    limit = local(cutoff)
    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("開示日はYYYY-MM-DDで指定してください")
    folder = root / "fins" / day
    # 後から届いた訂正は過去の判定に混ぜない。新しい版で消えた行も引き継がない。
    paths = sorted(p for p in folder.glob(f"*/{day}.json") if p.parent.name <= stamp_id(limit))
    if not paths:
        return None
    path = paths[-1]
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if data.pop("checksum") != digest(data) or data["date"] != day:
        raise ValueError("保存済みの決算に差異があります")
    received = local(datetime.fromisoformat(data["received"]))
    if received > limit or stamp_id(received) != path.parent.name or phase(day, received) != data["slot"]:
        raise ValueError("取得時刻が不一致です")
    validate(data["rows"], day, received)
    failure = latest_failure(root, day, limit)
    data["status"] = "observed" if data["slot"] == phase(day, limit) else "pending"
    if failure and datetime.fromisoformat(failure["received"]) > received:
        data["status"] = failure["reason"]
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fetch", action="store_true")
    mode.add_argument("--as-of", type=datetime.fromisoformat)
    args = parser.parse_args(argv)
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Autovest" / "jquants-light"
    day = args.date.isoformat()
    try:
        if args.fetch:
            if not os.environ.get("JQUANTS_API_KEY"):
                parser.error("JQUANTS_API_KEY が未設定です。通信は行っていません")
            data = capture(JQuantsClient(interval_sec=1.3), root, day, clock=lambda: datetime.now(JST))
        else:
            data = as_of(root, day, args.as_of)
            if data is None:
                failure = latest_failure(root, day, local(args.as_of))
    except (TypeError, KeyError, OSError, RuntimeError, OverflowError, AttributeError) as exc:
        parser.error(f"決算の取得・照合を停止しました ({type(exc).__name__})")
    except ValueError as exc:
        parser.error(str(exc))
    if data is None:
        print("この判断時点で使える記録はありません", failure["reason"] if failure else "未取得")
        return 1
    print(f"開示日 {day} 取得 {data['received']} {data['slot']} {len(data['rows'])}件")
    if data.get("status", "observed") != "observed":
        reason = {"pending": "夜間未取得", "empty": "空応答（開示なし・未配信の区別不可）",
                  "invalid": "形式不正", "error": "取得失敗"}[data["status"]]
        print(f"{reason}。上記は過去の版です。最新の判断には使用しません")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
