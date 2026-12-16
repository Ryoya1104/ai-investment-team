"""本人が開いた復旧画面から、対話ログイン後の取得を一度だけ要求する。"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

from swing.forward import JST

SCREENS = {"absent", "login", "visitor", "main", "closed", "unknown"}


def market_screen(wait_seconds=0, *, launch=False):
    """認証は操作しない。main も RSS 接続を保証しない。"""
    if type(wait_seconds) is not int or not 0 <= wait_seconds <= 900:
        raise ValueError("画面の待ち時間が範囲外です")
    if os.name != "nt":
        raise OSError("Windowsでご利用ください")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = Path(__file__).resolve().parent / "rss/MarketSpeedSession.ps1"
    args = [str(shell), "-NoProfile", "-NonInteractive", "-File", str(script),
            "-WaitSeconds", str(wait_seconds)]
    if launch:
        args.append("-Open")
    # Windows PowerShell 5.1 が PowerShell 7 のモジュールを読み込まないよう子プロセスだけ分離。
    child = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    proc = subprocess.run(args, capture_output=True, timeout=wait_seconds + 30, check=True,
                          creationflags=subprocess.CREATE_NO_WINDOW, env=child)
    screen = json.loads(proc.stdout)["screen"]
    if screen not in SCREENS:
        raise ValueError("画面を判定できません")
    return screen


def target(report, now):
    """後日補完を含め、当日の登録済み日足が未保存のときだけ対象にする。"""
    day = now.astimezone(JST).date().isoformat()
    recovery = report.get("recovery", {})
    if (recovery.get("state") == "available" and day in recovery["missing"]
            and report["latest"] in ("waiting", "retry_pending", "missing")):
        return day
    return None


def compatible(before, after, day):
    """認証待ちに未解決で終わった当日の定刻だけは、再取得の妨げにしない。"""
    if before["recovery"]["missing"] != after["recovery"]["missing"]:
        return False
    a, b = before["days"], after["days"]
    if a == b:
        return True
    if not a or not b or a[:-1] != b[:-1]:
        return False
    for row in (a[-1], b[-1]):
        if row.get("date") != day or row.get("saved") is not False or not row.get("slots"):
            return False
    start, finish = a[-1]["slots"], b[-1]["slots"]
    if set(start) != {"16:30", "20:30", "other"} or set(start) != set(finish) or start["other"] != finish["other"]:
        return False
    changed = [key for key in ("16:30", "20:30") if start[key] != finish[key]]
    return (len(changed) == 1 and start[changed[0]] == ["pending"]
            and finish[changed[0]] in (["absent"], ["failed"], ["incomplete"]))


def resume_once(read, idle, request, *, screen=market_screen, clock=None, wait_seconds=600):
    """呼出側で試験と権限を固定。request は必ず登録済みの取得だけを呼び出す。"""
    if type(wait_seconds) is not int or not 3 <= wait_seconds <= 900:
        raise ValueError("対話待ち時間は3〜900秒で指定してください")
    clock = clock or (lambda: datetime.now(JST))
    before = read()
    day = target(before, clock())
    if not day:
        return "skip"
    if not idle():
        return "busy"
    state = screen(wait_seconds, launch=True)
    if state != "main":
        return state
    after = read()
    if target(after, clock()) != day or not compatible(before, after, day):
        return "changed"
    if not idle():
        return "busy"
    if screen(0, launch=False) != "main":
        return "disconnected"
    if target(after, clock()) != day:
        return "changed"
    return "requested" if request(day) else "not_started"
