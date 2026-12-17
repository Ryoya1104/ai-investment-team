"""公式CLIの利用枠だけを読み、模擬帳簿とは別に時刻付きで保持する。"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
import subprocess
import tempfile
from threading import Timer

import chatgpt_research as cli
from swing.forward import JST


def request(exe):
    init = dict(clientInfo=dict(name="autovest_paper", title="Paper", version="1.0"))
    with tempfile.TemporaryDirectory() as tmp:
        cli.check_login(exe, tmp)
        with subprocess.Popen([str(exe), "app-server", "--listen", "stdio://"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              cwd=tmp, env=cli.environment(),
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
            def send(**msg):
                process.stdin.write(json.dumps(msg).encode()+b"\n")
                process.stdin.flush()

            def receive(identifier):
                for line in process.stdout:
                    data = json.loads(line)
                    if data.get("id") == identifier and "method" not in data:
                        return data["result"]
                raise ValueError("利用枠の応答なし")

            timer = Timer(15, process.kill)
            timer.start()
            try:
                send(id=0, method="initialize", params=init)
                receive(0)
                send(method="initialized", params={})
                send(id=1, method="account/rateLimits/read")
                result = receive(1)
                by_id = result.get("rateLimitsByLimitId")
                return by_id["codex"] if by_id else result["rateLimits"]
            finally:
                timer.cancel()
                if process.poll() is None:
                    process.stdin.close()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()


def snapshot(data, now):
    if data.get("limitId") not in (None, "codex") or now.tzinfo is None:
        raise ValueError("利用枠の種類または取得時刻が異なります")
    windows = []
    for key in ("primary", "secondary"):
        row = data.get(key)
        if row is None:
            continue
        used, minutes, epoch = (row.get(k) for k in ("usedPercent", "windowDurationMins", "resetsAt"))
        if (type(used) not in (float, int) or not 0 <= used <= 100
                or type(minutes) is not int or minutes <= 0):
            continue
        reset = datetime.fromtimestamp(epoch, JST).isoformat() if type(epoch) is int else None
        windows.append(dict(minutes=minutes, used=used, reset=reset))

    credits = data.get("credits") or {}
    balance = None
    if credits.get("unlimited") is True:
        balance = "上限なし"
    elif credits.get("balance") is not None:
        raw = str(credits["balance"])
        try:
            value = Decimal(raw)
            if value.is_finite() and value >= 0 and -10 <= value.as_tuple().exponent <= 10 and len(raw) <= 30:
                balance = format(value, "f")
        except InvalidOperation:
            pass
    if not windows and balance is None:
        raise ValueError("確認できる使用状況がありません")
    return dict(at=now.astimezone(JST).isoformat(), windows=windows, balance=balance)


def cached_snapshot(stored):
    at = datetime.fromisoformat(stored["at"])
    saved = {"credits": {"balance": stored["balance"], "unlimited": stored["balance"] == "上限なし"}}
    for key, w in zip(("primary", "secondary"), stored["windows"]):
        reset = datetime.fromisoformat(w["reset"]) if w["reset"] else None
        saved[key] = dict(usedPercent=w["used"], windowDurationMins=w["minutes"],
                          resetsAt=int(reset.timestamp()) if reset else None)
    return dict(snapshot(saved, at), cached=True)
