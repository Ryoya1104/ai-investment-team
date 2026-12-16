"""このPCの現ユーザー用にJ-Quantsの設定を保存する。取引機能は持たない。"""
from __future__ import annotations

import ctypes
import os
import tempfile
import urllib.request
from datetime import datetime
from pathlib import Path

from light_setup import check_access
from swing.jquants import JQuantsClient
from swing.local_day import JST


def root_dir():
    return Path(os.environ["LOCALAPPDATA"]) / "Autovest" / "jquants-light"


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("ptr", ctypes.c_void_p)]


def _protect(value: bytes, *, encrypt: bool) -> bytes:
    if os.name != "nt" or not value:
        raise ValueError("Windowsのユーザー設定を確認してください")
    buffer = ctypes.create_string_buffer(value)
    src = Blob(len(value), ctypes.addressof(buffer))
    dst = Blob()
    lib = ctypes.WinDLL("crypt32", use_last_error=True)
    func = lib.CryptProtectData if encrypt else lib.CryptUnprotectData
    # CRYPTPROTECT_UI_FORBIDDEN のみ。マシン全体には許可しない。
    if not func(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise OSError("Windowsのデータ保護に失敗しました")
    try:
        return ctypes.string_at(dst.ptr, dst.size)
    finally:
        ctypes.memset(dst.ptr, 0, dst.size)
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dst.ptr))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class LightClient(JQuantsClient):
    def __init__(self, key):
        self.calls = 0
        self.opener = urllib.request.build_opener(NoRedirect())
        super().__init__(api_key=key, interval_sec=1.3, opener=self.counted_open)

    def counted_open(self, req, *, timeout):
        self.calls += 1
        return self.opener.open(req, timeout=timeout)


def client_for(key):
    if not key or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise ValueError("入力形式を確認してください")
    return LightClient(key)


def load_client():
    value = (root_dir() / "connection.dpapi").read_bytes()
    return client_for(_protect(value, encrypt=False).decode("ascii"))


def configure(key):
    day = check_access(client_for(key), datetime.now(JST).date())
    protected = _protect(key.encode("ascii"), encrypt=True)
    if _protect(protected, encrypt=False) != key.encode("ascii"):
        raise ValueError("暗号化の確認に失敗しました")
    root = root_dir()
    root.mkdir(parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=root, delete=False)
    path = Path(f.name)
    try:
        with f:
            f.write(protected)
        path.rename(root / "connection.dpapi")  # Windowsでは既存の設定を上書きしない
    finally:
        path.unlink(missing_ok=True)
    return day


def setup_window():
    import tkinter as tk
    from tkinter import ttk

    window = tk.Tk()
    window.title("AUTOVEST | J-Quants Light")
    frame = ttk.Frame(window, padding=20)
    frame.pack()
    ttk.Label(frame, text="J-Quants Light の自動取得を設定", font=("Yu Gothic UI", 15, "bold")).pack(anchor="w")
    ttk.Label(frame, text="公式の API Key を貼り付けてください。接続を確認し、\nこの Windows ユーザー用に暗号化して保存します。").pack(anchor="w", pady=10)
    entry = ttk.Entry(frame, width=48, show="*", exportselection=False)
    entry.pack(fill="x")
    status = tk.StringVar(value="保存先はこの端末です。発注機能はありません。")
    ttk.Label(frame, textvariable=status, wraplength=402).pack(anchor="w", pady=12)

    def save():
        key = entry.get().strip()
        entry.delete(0, "end")
        if not key:
            status.set("キーが空です。")
            return
        button.configure(state="disabled")
        status.set("前営業日の比較ETFで接続を確認しています…")
        window.update_idletasks()
        try:
            day = configure(key)
        except FileExistsError:
            status.set("既存の設定を保持しました。")
        except Exception:
            status.set("接続または保存が未完了です。キー・通信・利用状況を確認してください。")
            button.configure(state="normal")
        else:
            status.set(f"{day} の日足を確認。暗号化して保存しました。")
            entry.configure(state="disabled")
            button.configure(text="閉じる", command=window.destroy, state="normal")

    button = ttk.Button(frame, text="接続を確認して暗号化保存", command=save)
    button.pack(fill="x")
    entry.focus_set()
    window.mainloop()


if __name__ == "__main__":
    setup_window()
