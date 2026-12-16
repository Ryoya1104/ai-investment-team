"""初回の仮説と対になった懸念を、各日までの資料だけで再検査する。"""
from __future__ import annotations

from html import escape as esc
import math

from swing.bars import readjust
from swing.materials import MATERIALS
from team_elements import table
import team_exchange as ex
from team_signals import ITEMS, describe, price_signs


def signals(series, index, roles):
    # 将来の分割を過去に適用しない。高値は各日から見て直前60日。
    bars = readjust(series[:index+1])
    values = {}
    for role in sorted(roles):
        fields = MATERIALS[role](bars, index)
        if fields:
            values.update(price_signs(role, fields))
    return values


def trace(series, code, day, sessions, issues):
    if not set(issues) <= set(ex.ANSWERS) | {"F5"}:
        raise ValueError("日足と決算の論点が不正です")
    data = {k: dict(status="needs_filing") for k in issues if k.startswith("F")}
    keys = [k for k in issues if k not in data]
    if not keys:
        return data
    if series is None:
        return {**data, **{k: dict(status="missing") for k in keys}}
    days = [b.date for b in series]
    offset = len(days) - len(sessions) - 1
    if (offset < 0 or days[offset:] != [day, *sessions] or days != sorted(set(days))
            or any(b.code != code for b in series)
            or any(not math.isfinite(x) or x <= 0 for b in series for x in (b.o, b.h, b.l, b.c, b.factor))
            or any(not math.isfinite(b.volume) or b.volume < 0 for b in series)):
        raise ValueError("対象会社と時点・日足を確認できません")
    roles = {ITEMS[k][0] for k in keys}
    initial = signals(series, offset, roles)
    if any(initial.get(k) != -1 for k in keys):
        raise ValueError("当初の懸念を当時の日足から再現できません")
    follow = [signals(series, i, roles) for i in range(offset+1, len(series))]
    for key in keys:
        values = [record.get(key) for record in follow]
        first = next((d for d, v in zip(sessions, values, strict=True) if v == 1), None)
        data[key] = dict(status="observed" if follow else "not_due", values=values,
                         missing=values.count(None), first=first)
    return data


def inspect(reg, horizon, market, issues):
    labels = reg["initial"]["rows"]
    if not set(issues) <= set(labels) or not 1 <= horizon <= len(reg["scheduled"]):
        raise ValueError("登録した候補・営業日が不足しています")
    return {k: trace(market.get(labels[k]["code"]), labels[k]["code"], reg["date"],
                     reg["scheduled"][:horizon], row) for k, row in issues.items()}


def observation(key, entry):
    if entry["status"] != "observed":
        return {"missing": "日足不足", "needs_filing": "決算の確認が必要", "not_due": "未到来"}[entry["status"]]
    value = entry["values"][-1]
    result = describe(key, value, include_flat=True) if value is not None else "比較不能"
    first = entry["first"]
    more = f"最初に上回った日　{esc(first)}" if first else "上回った日は未確認"
    if entry["missing"]:
        more += f' ／ 比較不能 {entry["missing"]}日'
    return esc(result) + "<small>" + more + "</small>"


def block(issues, origins, outcomes):
    if not issues:
        return ""
    rows = []
    for label, items in issues.items():
        company = esc(origins[label]["name"])
        for key, issue in items.items():
            caption = company + "<small>" + esc(ITEMS[key][1]) + "</small>"
            if issue["before"] and not issue["after"]:
                caption += "<small>対話後は最優先から外れた</small>"
            initial = esc(issue["observation"]) + "<small>" + esc(issue["check"]) + "</small>"
            latest = [observation(key, day[label][key]) for day in outcomes.values()]
            if not latest:
                latest = ["決算開示を確認" if key.startswith("F") else "後日の日足で確認"]
            rows.append([caption, initial, *latest])
    headings = ["会社と論点", "当初の観測と次の確認", *([str(n) + "日目まで" for n in outcomes] or ["必要な資料"])]
    return (f'<details><summary>懸念を挙げた{len(rows)}論点を後日の資料で確認</summary>'
            + table(headings, rows)
            + '<small>「上回った日」は各指標が比較対象を超えた最初の観測日です。期間の最終日の状態も併記します。'
            '高値は各日の直前60日、上昇日の商いとの比較は変わらずの日を下落側に含めます。'
            '改善が続くとは限らず、株価上昇や問題の解決を意味しません。</small></details>')
