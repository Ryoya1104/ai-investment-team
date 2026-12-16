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
    if target(after, clock()) != day or before["days"] != after["days"]:
        return "changed"
    if not idle():
        return "busy"
    if screen(0, launch=False) != "main":
        return "disconnected"
    if target(after, clock()) != day:
        return "changed"
    return "requested" if request(day) else "not_started"
