"""架空の応答と一時台帳だけで二重起動・切断・売り条件の失敗を検査する。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

import manual_check as book

DAY = "2026-01-05"
NEXT = "2026-01-06"


def record(path, version, action, day=DAY, until=""):
    bought = action == "buy"
    event = dict(action=action, code="0000", day=day, price="500" if bought else "",
                 fee="55" if bought else "", until=until)
    return book.append(path, day, version, event)


def reserve(path, day, connected, barrier=None):
    """通信前の想定で照合済みの版を使い、一時台帳へ手続き中を先に記録する。"""
    if not connected:
        return False
    state = book.read(path, day)
    if state["blocked"] or state["last"] == day:
        return False
    if barrier:
        barrier.wait(timeout=10)
    try:
        record(path, state["version"], "pending", day)
    except ValueError:
        return False
    return True


def scenario(mode):
    # 呼出側から口座、銘柄、台帳、発注先を指定できない。
    with TemporaryDirectory() as folder:
        path = Path(folder)/"rehearsal.sqlite3"
        book.initialize(path)
        if mode == "offline":
            if reserve(path, DAY, False) or book.read(path, DAY)["count"]:
                raise ValueError("切断中に手続き開始")
            return dict(reserved=0, stopped=True, unprotected=False)
        if mode == "duplicate":
            barrier = Barrier(2)
            with ThreadPoolExecutor(max_workers=2) as pool:
                tasks = [pool.submit(reserve, path, DAY, True, barrier) for _ in range(2)]
                accepted = sum(t.result() for t in tasks)
        else:
            accepted = int(reserve(path, DAY, True))
        if accepted != 1:
            raise ValueError("仮手続きの重複か欠落")
        # 受付後のプロセス終了は pending のまま。成否不明でも自動取消・再送をしない。
        state = book.read(path, DAY)
        if mode == "ack_lost":
            record(path, state["version"], "alert")
        elif mode in ("sell_rejected", "sell_timeout", "expired", "covered", "after_fill"):
            filled = record(path, state["version"], "buy")
            if mode in ("sell_rejected", "sell_timeout"):
                record(path, filled["version"], "alert")
            elif mode in ("expired", "covered"):
                until = NEXT if mode == "expired" else "2026-01-07"
                record(path, filled["version"], "cover", until=until)
        elif mode not in ("duplicate", "restart"):
            raise ValueError("不明な試験")
        # 全接続を閉じた後に同日・翌営業日とも再試行する。
        if reserve(path, DAY, True) or reserve(path, NEXT, True):
            raise ValueError("照合前の再実行を許可")
        state = book.read(path, NEXT)
        return dict(reserved=accepted, stopped=state["blocked"], unprotected=state["unprotected"])


CASES = {"duplicate": False, "offline": False, "ack_lost": False, "restart": False,
         "after_fill": True, "sell_rejected": True, "sell_timeout": True,
         "expired": True, "covered": False}


def run():
    results = {}
    for case, alarm in CASES.items():
        result = scenario(case)
        if result != dict(reserved=int(case != "offline"), stopped=True, unprotected=alarm):
            raise ValueError("停止または保有警告の不一致 " + case)
        results[case] = result
    return results


if __name__ == "__main__":
    for key, result in run().items():
        print(key, "仮受付", result["reserved"], "新規抑止", result["stopped"],
              "売り条件警告", result["unprotected"])
    print("架空の一時台帳のみ。外部送信・実注文なし")
