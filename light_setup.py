"""J-Quantsの契約前は無通信で点検する。利用開始後の接続確認は明示指定だけ。"""
from __future__ import annotations

import argparse
import getpass
import os
import shutil
import sys
import tempfile
import warnings
from datetime import datetime, timedelta
from pathlib import Path

import light_day
import light_fins
from swing.jquants import JQuantsClient, business_days
from swing.local_day import JST


class InterruptedDemo(light_day.Demo):
    def __init__(self):
        super().__init__()
        self.completed = set()
        self.interrupted = False

    def _get(self, path, params):
        if path.endswith("/daily"):
            if len(self.completed) == 10 and not self.interrupted:
                self.interrupted = True
                raise ConnectionAbortedError("架空の通信中断")
            if params["date"] in self.completed:
                raise ValueError("保存済みの日足が再要求されました")
            self.completed.add(params["date"])
        return super()._get(path, params)


class Filings:
    def __init__(self):
        self.rows = []

    def _get(self, path, params):
        if path != "/fins/summary":
            raise ValueError("決算の取得先が不正です")
        return self.rows


def check_filings(root, now):
    client = Filings()
    day = now.date().isoformat()
    evening = now.replace(hour=19)
    night = evening + timedelta(hours=6)
    row = dict(DiscDate=day, DiscTime="15:30:00", Code="10000", DiscNo="1", OP="10")
    client.rows = [row]
    light_fins.capture(client, root, day, clock=lambda: evening)
    client.rows = []
    try:
        light_fins.capture(client, root, day, clock=lambda: night)
    except ValueError:
        pass
    recovered = night + timedelta(minutes=10)
    client.rows = [dict(row, OP="15")]
    light_fins.capture(client, root, day, clock=lambda: recovered)
    for stamp, status, op in [(evening, "observed", "10"), (night, "empty", "10"),
                              (recovered, "observed", "15")]:
        data = light_fins.as_of(root, day, stamp)
        if not data or data["status"] != status or data["rows"][0]["OP"] != op:
            raise ValueError("決算の版と判断時刻を再現できません")


def offline(parent):
    parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent, prefix="light-test-") as temp:
        root = Path(temp) / "original"
        demo = InterruptedDemo()

        def collect(folder):
            return light_day.collect(demo, folder, clock=lambda: demo.now, min_stocks=30)

        try:
            collect(root)
        except ConnectionAbortedError:
            if not demo.interrupted or (root / "research").exists():
                raise ValueError("中断時の状態が不正です")
        else:
            raise ValueError("中断を再現できません")
        result = collect(root)
        restored = shutil.copytree(root, Path(temp) / "restored")
        if (result["usable"] != 31 or result["sessions"] != light_day.HISTORY
                or result["stage"] != "research_only" or result != collect(restored)):
            raise ValueError("日足の復元結果が一致しません")
        check_filings(restored, demo.now)
        return result["usable"], result["sessions"]


def check_access(client, today):
    # 引け前・休日でも配信済みのはずの前営業日で確認。キャッシュを作らない。
    start = today - timedelta(days=21)
    end = today - timedelta(days=1)
    calendar = client._get("/markets/calendar", {"from": start.isoformat(), "to": end.isoformat()})
    expected = {(start + timedelta(days=i)).isoformat() for i in range(21)}
    if (len(calendar) != len(expected) or {r["Date"] for r in calendar} != expected
            or any(str(r["HolDiv"]) not in {"0", "1", "2", "3"} for r in calendar)):
        raise ValueError("取引カレンダーの期間を確認できません")
    dates = business_days(calendar)
    if not dates:
        raise ValueError("前営業日を確認できません")
    day = dates[-1]
    rows = client._get("/equities/bars/daily", {"date": day, "code": light_day.BENCHMARK_CODE})
    indexed = light_day.index_rows(rows, day)
    if len(indexed) != 1 or not light_day.checked_bar(indexed[light_day.BENCHMARK_CODE]):
        raise ValueError("前営業日の日足を確認できません")
    return day


def interactive_input():
    if not sys.stdin or not sys.stdin.isatty():
        return False
    if os.name != "nt":
        return True
    # WindowsではNULもisatty()が真。getpassがコンソール入力を待つ前に区別する。
    import ctypes
    import msvcrt

    handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno()))
    mode = ctypes.c_ulong()
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-access", action="store_true", help="利用開始後のみ。公式APIに接続")
    args = parser.parse_args(argv)
    try:
        if not args.check_access:
            parent = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Autovest"
            count, days = offline(parent)
            print(f"事前点検 合格（架空{count}銘柄・{days}営業日）")
            print("中断後の再開・復元・決算の再取得を確認。通信・課金・発注なし。実配信は未確認です。")
            return 0
        if not interactive_input():
            raise ValueError("対話端末で実行してください")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            key = getpass.getpass("Light利用開始後のAPIキー（非表示・保存なし、空欄で中止） ").strip()
        if not key:
            print("中止しました。通信なし。")
            return 1
        day = check_access(JQuantsClient(api_key=key, interval_sec=1.3), datetime.now(JST).date())
        print(f"接続確認 合格。{day} の比較ETFの日足を確認。日次の自動実行は未設定です。")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("中止しました。")
        return 1
    except (OSError, ValueError, TypeError, RuntimeError, KeyError, AttributeError,
            OverflowError, IndexError, getpass.GetPassWarning) as exc:
        if args.check_access:
            print("接続未確認。端末、利用開始状況、キー、配信状態を確認してください。")
        else:
            print(f"事前点検に失敗しました。保存先と試験結果を確認してください（{type(exc).__name__}）")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
