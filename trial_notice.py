"""試験の最終取得に問題があるときの対処を表示する。Windowsの画面通知は明示指定時のみ。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

from swing.forward import JST
from trial_reliability import summarize


def notice(report, now):
    """過去に補完済みの日があっても、当日の対処が必要な場合だけ表示する。"""
    today = now.astimezone(JST).date().isoformat()
    recovery = report.get("recovery", {})
    if report["status"] == "invalid" or recovery.get("state") == "review":
        return "review", "登録内容または完了記録の照合が必要です。既存の記録を変更せず点検してください。"
    if recovery.get("state") == "ended":
        return "ended", "日足が不足したまま取得期間が終了しました。試験の記録を確認してください。"
    if report["latest"] != "missing" or recovery.get("state") != "available":
        return None
    day = report["days"][-1]
    if day["date"] != today or day["status"] != "missing":
        return None
    reason = day["attempt"]
    text = {
        "absent": "本日の起動記録がありません。Windowsのサインインとタスクを確認してください。",
        "failed": "起動後にエラーで終了しました。マーケットスピード II とRSSの接続を確認してください。",
        "stalled": "開始後の完了記録がありません。処理が停止しているか確認してください。",
        "incomplete": "取得処理が終了し、日足に不足が残りました。保存記録と接続を確認してください。",
    }[reason]
    if reason != "absent" and day["slots"]["20:30"] == ["absent"]:
        text = "夜の定刻に起動記録がありません。別の時間帯では" + text
    slot = recovery["next_slot_jst"]
    tail = ("次の定刻は " + slot[:16].replace("T", " ") + " です。" if slot else
            "本日が最終日です。次の定刻はありません。")
    return reason, text + "\n接続後、タスクが待機中なら本日中に再実行できます。\n" + tail


def popup(message):
    if os.name != "nt":
        raise OSError("Windows required")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = ("$ErrorActionPreference='Stop';"
              "$r=(New-Object -ComObject WScript.Shell).Popup($env:AV_NOTICE,15,'AUTOVEST',48);"
              "if ($r -eq 1){'acknowledged'} elseif ($r -eq -1){'timeout'} else {exit 1}")
    result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
                            check=True, capture_output=True, timeout=30,
                            creationflags=subprocess.CREATE_NO_WINDOW, env=dict(os.environ, AV_NOTICE=message))
    state = result.stdout.strip().decode("ascii")
    if state not in ("timeout", "acknowledged"):
        raise OSError("Unexpected response")
    return state


def show_once(directory, day, reason, message):
    folder = directory / day
    folder.mkdir(parents=True, exist_ok=True)
    marker = folder / (reason + ".txt")
    try:
        stream = marker.open("x", encoding="ascii")
    except FileExistsError:
        return "suppressed"
    try:
        with stream:
            state = popup(message)
            stream.write(state)
        return state
    except Exception:
        marker.unlink(missing_ok=True)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plan-sha", required=True)
    parser.add_argument("--calendar-sha", required=True)
    parser.add_argument("--show", type=Path, metavar="FOLDER", help="Windows通知用の試験外の履歴保存先")
    args = parser.parse_args(argv)
    now = datetime.now(JST)
    try:
        report = summarize(args.root, args.plan_sha, args.calendar_sha, now)
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        report = {"status": "invalid"}
    issue = notice(report, now)
    reason, message = issue or (None, None)
    output = dict(reason=reason, message=message, display="off")
    if issue and args.show is not None:
        try:
            trial = hashlib.sha256(str(args.root.resolve()).encode()).hexdigest()[:16]
            directory = (args.show / trial).resolve()
            if directory.is_relative_to(args.root.resolve()):
                raise ValueError("試験外の保存先が必要です")
            day = report["days"][-1]["date"] if reason == "ended" else now.date().isoformat()
            output["display"] = show_once(directory, day, reason, message)
        except (OSError, KeyError, ValueError, subprocess.SubprocessError):
            output["display"] = "error"
    print(json.dumps(output, ensure_ascii=False))
    return 2 if output["display"] == "error" else int(bool(issue))


if __name__ == "__main__":
    raise SystemExit(main())
