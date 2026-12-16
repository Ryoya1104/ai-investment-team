"""同じ資料を共有した弱気・リスク・統括で、同じ観測が繰り返された箇所を示す。"""
from __future__ import annotations

from html import escape as esc

import team_exchange as ex
from team_signals import ITEMS


def classify(row):
    bear = row["弱気"] or {}
    focus = bear.get(ex.FOCUS, ex.SKIP)
    attention = row["リスク"]["注目"]
    lead = row["統括"]["根拠"]
    if (focus != ex.SKIP and focus not in ITEMS) or attention not in (*ITEMS, "仮条件", "資料不足"):
        raise ValueError("初回議論の観測項目が不正です")
    if attention not in ITEMS:
        kind = "condition"
    elif attention == focus:
        kind = "same"
    elif attention in bear.values():
        kind = "secondary"
    else:
        kind = "other"
    changed = (row["単独"]["評価"] == ex.APPRAISE[0]) != (row["統括"]["評価"] == ex.APPRAISE[0])
    return dict(kind=kind, has_focus=focus != ex.SKIP, triple=kind == "same" and lead == focus,
                changed=changed)


def explanation(case, row):
    item = classify(row)
    key = row["リスク"]["注目"]
    reason = {
        "condition": "観測項目以外を確認",
        "same": "主な反証と同じ観測",
        "secondary": "弱気が別に挙げた観測",
        "other": "弱気の指摘とは別の観測" if item["has_focus"] else "主な反証なし",
    }[item["kind"]]
    if item["triple"]:
        reason = "弱気・リスク・統括が同じ観測を引用。根拠は1件"
    title = ITEMS[key][1] if key in ITEMS else key
    if case["gate"] != "passed":
        reason += "。仮条件により「要確認」は必須"
    return f'{esc(title)}<small>{reason}</small>'


def summary(rows):
    items = [classify(r) for r in rows]
    if not items:
        return ""
    n = sum(x["has_focus"] for x in items)
    shared = sum(x["kind"] == "same" for x in items)
    triple = sum(x["triple"] for x in items)
    changes = sum(x["changed"] for x in items)
    overlap = sum(x["changed"] and x["triple"] for x in items)
    intro = (f"主な反証があった{n}件のうち、リスクも同じ観測を挙げたのは{shared}件。"
             f"統括もその観測を挙げたのは{triple}件です。" if n else "主な反証の選択はありませんでした。")
    change = (f"単独と統括で追跡が変わった{changes}件のうち、三者が同じ観測を挙げたのは{overlap}件です。"
              if changes else "単独と統括で追跡対象は同じです。")
    return f"""<div class="rail"><h3>同じ根拠を繰り返していないか</h3>
    <p>初回の議論の延べ{len(items)}件を点検。{intro}{change}</p>
    <small>リスクは先に弱気の指摘を読み、統括はその両方を読みました。同じ観測の繰り返しは独立した証拠に数えません。
    結果を見た後の確認で、判断の原因や正しさは分かりません。別の指標も同じ日足や決算に基づくことがあります。</small></div>"""
