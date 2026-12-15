"""日次処理の終了予定後、端末内の記録を独立に点検する。"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, time
from pathlib import Path

from .local_day import JST

ISSUES = {
    "calendar": "当日の営業日情報を確認できません。取引カレンダーを更新してください。",
    "absent": "日次記録がありません。起動状況と保存先を確認してください。",
    "stalled": "日次処理が未完了です。進捗を確認し、停止していれば再実行してください。",
    "missing": "CSV未着です。ExcelとRSSの接続、出力先を確認してください。",
    "blocked": "日次検査で停止しました。状態ファイルの理由を確認してください。",
    "invalid": "状態と研究資料を照合できません。日付、件数とファイルを確認してください。",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def inspect(root, calendar, now, after):
    now = now.astimezone(JST)
    day = now.date().isoformat()
    if now.time() < after:
        return "early"
    try:
        flags = [str(r["HolDiv"]) for r in read(calendar) if r["Date"] == day]
    except (OSError, ValueError, KeyError, TypeError):
        return "calendar"
    if flags in (["0"], ["3"]):
        return "closed"
    if flags not in (["1"], ["2"]):
        return "calendar"
    try:
        status = read(root / "status" / f"{day}.json")
    except FileNotFoundError:
        return "absent"
    except (OSError, ValueError):
        return "invalid"
    try:
        updated = datetime.fromisoformat(status["updated"])
        if (status["date"] != day or updated.tzinfo is None or updated > now
                or updated.astimezone(JST).date() != now.date()):
            return "invalid"
        state = status["state"]
        if state in ("waiting", "checking"):
            return "stalled"
        if state in ("missing", "blocked"):
            return state
        if state not in ("no_candidates", "ready"):
            return "invalid"
        data = read(root / "research" / f"{day}.json")
        if data["date"] != day or data["stage"] != "research_only" or data["record"]["date"] != day:
            return "invalid"
        for key in ("usable", "expected", "candidates", "tasks"):
            if type(status[key]) is not int or status[key] < 0:
                return "invalid"
        if not 0 < status["usable"] <= status["expected"]:
            return "invalid"
        if any(data[k] != status[k] for k in ("usable", "expected")):
            return "invalid"
        for key, rows in (("tasks", data["tasks"]), ("candidates", data["record"]["candidates"])):
            if not isinstance(rows, list) or len(rows) != status[key]:
                return "invalid"
        if (state == "ready") != (status["candidates"] > 0):
            return "invalid"
        return state
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return "invalid"


def chime():
    import winsound
    wav = Path(os.environ["WINDIR"]) / "Media" / "Windows Notify Calendar.wav"
    winsound.PlaySound(str(wav), winsound.SND_FILENAME | winsound.SND_NODEFAULT)


def notify(root, day, state, play=chime):
    marker = root / "alerts" / f"{day}.txt"
    if state not in ISSUES:
        if state != "early":
            marker.unlink(missing_ok=True)
        return
    marker.parent.mkdir(parents=True, exist_ok=True)
    if marker.exists() and marker.read_bytes() == state.encode():
        return
    play()
    marker.write_bytes(state.encode())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--calendar", type=Path, required=True)
    parser.add_argument("--after", required=True, help="点検開始の日本時間 HH:MM")
    parser.add_argument("--sound", action="store_true")
    args = parser.parse_args(argv)
    try:
        after = datetime.strptime(args.after, "%H:%M").time()
    except ValueError:
        parser.error("点検開始は HH:MM で指定してください")
    if after < time(15, 30):
        parser.error("引け後の点検時刻を指定してください")
    now = datetime.now(JST)
    state = inspect(args.root, args.calendar, now, after)
    if state in ISSUES:
        print(ISSUES[state])
    if args.sound:
        try:
            notify(args.root, now.date().isoformat(), state)
        except (ImportError, KeyError, RuntimeError, OSError):
            parser.error("Windowsの通知音または通知履歴を確認してください")
    return int(state in ISSUES)


if __name__ == "__main__":
    raise SystemExit(main())
