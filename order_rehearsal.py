"""架空の応答と一時台帳だけで二重起動・切断・売り条件の失敗を検査する。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

import manual_check as book

DAY = "2026-01-05"
NEXT = "2026-01-06"


def record(path, version, action, day=DAY, until=""):
    executed = action in ("buy", "sell")
    event = dict(action=action, code="0000", day=day, price="500" if executed else "",
                 fee="55" if executed else "", until=until)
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


def overnight(filled):
    """金曜夜の仮受付から日付をまたいで再読し、未成立と保有中の失効を区別する。"""
    friday, monday, expiry, later = "2026-01-16", "2026-01-19", "2026-01-20", "2026-01-21"
    trace = []
    with TemporaryDirectory() as folder:
        path = Path(folder)/"overnight.sqlite3"
        book.initialize(path)

        def check(day, status, count, realized=0):
            state = book.read(path, day)
            if (state["status"] != status or state["count"] != count or state["realized"] != realized
                    or state["unprotected"] != (status == "held") or state["blocked"] != (status != "closed")):
                raise ValueError(f"{day} の照合状態または手数料込み損益の相違")
            # 照合済みでも同日の再受付は禁止。読取り直して台帳の不変も検査する。
            if reserve(path, day, True) or book.read(path, day) != state:
                raise ValueError("日付をまたぐ手続きの重複")
            trace.append(dict(day=day, status=status, count=count, realized=realized,
                              unprotected=state["unprotected"]))
            return state["version"]

        if not reserve(path, friday, True):
            raise ValueError("夜間の仮受付に失敗")
        check(friday, "pending", 1)
        version = check(monday, "pending", 1)
        if not filled:
            record(path, version, "cancel", monday)
            check(monday, "closed", 2)
            return trace

        record(path, version, "buy", monday)
        version = check(monday, "held", 2)
        record(path, version, "cover", monday, expiry)
        check(monday, "covered", 3)
        version = check(expiry, "held", 3)
        # 売り条件の期限到来は、未成立の買いの取消として処理できない。
        try:
            record(path, version, "cancel", expiry)
        except ValueError:
            pass
        else:
            raise ValueError("保有中の取消を許可")
        if check(later, "held", 3) != version:
            raise ValueError("売り条件の照合前に台帳が変化")
        record(path, version, "cover", later, "2026-01-23")
        version = check(later, "covered", 4)
        record(path, version, "sell", "2026-01-22")
        check("2026-01-22", "closed", 5, -110)
    return trace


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
    for filled, label in ((False, "翌営業日未成立"), (True, "売り期限後も保有")):
        trace = overnight(filled)
        print(label, "照合回数", len(trace), "売り条件警告日", [s["day"] for s in trace if s["unprotected"]],
              "確定損益", trace[-1]["realized"], "円")
    print("架空の一時台帳のみ。外部送信・実注文なし")
