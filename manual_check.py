"""本人の照合メモ。楽天への接続・注文・取消機能は持たない。"""
from __future__ import annotations

from contextlib import closing
from datetime import date
from decimal import Decimal
import json
import re
import sqlite3

from swing.forward import JST, digest

CAP = 100_000
SHARES = 100
# 本人用の費用込み想定損失。TOTAL は従来の保護用の停止値。証券口座への制限ではない。
ONE = 1_000
TOTAL = 5_000
ACTIONS = {
    "pending": "買い手続き中・未約定",
    "cancel": "未約定のまま取消・失効を確認",
    "buy": "100株の買い約定を確認",
    "cover": "売り条件の有効期限を確認",
    "alert": "注文状態不明・要照合",
    "sell": "100株の売り約定を確認",
}
STATES = {"empty":"記録なし", "pending":"注文中・重複注意", "held":"保有・売り条件未確認",
          "covered":"保有・売り条件を記録済み", "alert":"注文状態の照合が必要", "closed":"前回照合済み"}


def location(home):
    return home.parent/"manual-check"/"records.sqlite3"


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb"):
        pass
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, payload TEXT NOT NULL, seal TEXT NOT NULL)")
        conn.execute("CREATE TABLE state (id INTEGER PRIMARY KEY CHECK(id=1), head TEXT NOT NULL)")
        conn.execute("INSERT INTO state VALUES (1,'')")


def number(value, price=False):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,2})?",value):
        raise ValueError("金額は半角数字で入力してください。無料は0円です")
    v = Decimal(value)
    if price and v <= 0:
        raise ValueError("約定単価は正の数で入力してください")
    return v


def snapshot(rows, today):
    """取引日の順で手入力を検証。金額は税引き前、約定手数料込み。"""
    active, last, trail = None, "", []
    pnl = Decimal(0)
    prev, freeze = "", False
    for index, raw, seal in rows:
        event = json.loads(raw)
        if index != len(trail)+1 or digest([prev, index, event]) != seal:
            raise ValueError("記録の連続性を確認してください")
        prev = seal
        action, code, day = event["action"], event["code"], event["day"]
        if (action not in ACTIONS or not re.fullmatch(r"[0-9][0-9A-Z]{3}",code)
                or day != date.fromisoformat(day).isoformat() or day < last or day > today):
            raise ValueError("4桁コードと記録日を確認してください。未来日・日付の逆転は不可です")
        if active and active["code"] != code:
            raise ValueError("前の銘柄が未照合です")
        if action not in ("buy","sell") and (event["price"] or event["fee"]):
            raise ValueError("約定以外の操作では単価と手数料を空欄にしてください")
        if action != "cover" and event["until"]:
            raise ValueError("期限は売り条件の確認時だけ入力してください")
        entry = dict(day=day, code=code, label=ACTIONS[action])
        held = bool(active and "cost" in active)
        if action == "pending":
            if active or freeze or last == day:
                raise ValueError("未照合・損失警告または同日重複のため新しい手続きは記録できません")
            active = dict(code=code, status="pending")
        elif action == "alert":
            active = active or dict(code=code)
            active.update(status="alert", until=None)
        elif action == "cancel":
            if not active or held:
                raise ValueError("買い約定後や注文記録なしの取消は記録できません")
            active = None
        elif action == "cover":
            until = event["until"]
            if not held or not until or until < day or date.fromisoformat(until).isoformat() != until:
                raise ValueError("保有銘柄と売り条件の有効期限を確認してください")
            active.update(status="covered", until=until)
            entry.update(until=until)
        else:
            unit, fee = number(event["price"], True), number(event["fee"])
            entry.update(price=float(unit), fee=float(fee))
            if action == "buy":
                if not active or held:
                    raise ValueError("未約定の手続き記録が必要です。重複登録も確認してください")
                cost = unit*SHARES+fee
                # 実際の超過は記録し、次の確認を止める。
                freeze |= cost > min(CAP, CAP+pnl)
                active = dict(code=code, status="held", cost=cost)
            else:
                if not held:
                    raise ValueError("買い記録がありません")
                change = unit*SHARES-fee-active["cost"]
                pnl += change
                entry.update(pnl=float(change))
                freeze |= pnl <= -TOTAL
                active = None
        trail.append(entry)
        last = day
    status = active["status"] if active else ("closed" if trail else "empty")
    until = active.get("until") if active else None
    if until and until <= today:
        status = "held"
    unprotected = bool(active and "cost" in active and status != "covered")
    warning = "保有・売り条件要照合" if status == "alert" and unprotected else STATES[status]
    return dict(version=prev, status=status, state=warning, unprotected=unprotected,
                code=active["code"] if active else None,
                until=until, blocked=bool(active or freeze), freeze=freeze, last=last,
                realized=float(pnl), count=len(trail), recent=trail[-12:][::-1])


def load(conn, today):
    head, = conn.execute("SELECT head FROM state WHERE id=1").fetchone()
    data = snapshot(conn.execute("SELECT id,payload,seal FROM events ORDER BY id"), today)
    if head != data["version"]:
        raise ValueError("記録の末尾が一致しません")
    return data


def read(path, today):
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=1)) as conn:
        conn.execute("BEGIN")
        return load(conn, today)


def append(path, today, expected, event):
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=1)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        current = load(conn, today)
        if current["version"] != expected:
            raise ValueError("他の画面で更新されました。開き直してください")
        i = current["count"]+1
        checksum = digest([expected,i,event])
        conn.execute("INSERT INTO events VALUES (?,?,?)",(i,json.dumps(event),checksum))
        conn.execute("UPDATE state SET head=? WHERE id=1",(checksum,))
        return load(conn,today)


def summary(home, at):
    config = dict(cap=CAP, shares=SHARES, one=ONE, total=TOTAL)
    try:
        data = read(location(home), at.astimezone(JST).date().isoformat())
        del data["version"]
        return dict(config,**data)
    except (OSError, ValueError, sqlite3.Error, LookupError, TypeError, AttributeError, OverflowError):
        return dict(config, state="台帳を照合できません", blocked=True, error=True)
