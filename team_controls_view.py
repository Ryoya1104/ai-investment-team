"""同じ初回の候補を使い、事前に照合した判断の違いを比較する。"""
from __future__ import annotations

from html import escape as esc

import team_controls as controls
from team_elements import table
from team_history_score import paired
import team_prices

HEADS = {
    "initial": "単独 → 統括",
    "A": "対話　A 通常順", "A_reverse": "対話　A 逆順",
    "B": "対話　B 通常順", "B_reverse": "対話　B 逆順",
    "risk": "注目点　通常順", "risk_reverse": "注目点　逆順",
}
NOT_SCORED = {"no_selection": "対象なし", "no_topics": "対話なし", "missing": "価格不足"}


def selections(record, origins):
    def group(name):
        if name in record["missing"]:
            return "対話なし"
        members = record["selected"][name]
        if not members:
            return "対象なし"
        return "、".join(f'<a href="#{k}">{esc(origins[k]["name"])}</a>' for k in members)

    lines = []
    for k, (a, b) in controls.PAIRS.items():
        same = "比較なし" if a in record["missing"] else (
            "同じ" if set(record["selected"][a]) == set(record["selected"][b]) else "変化あり")
        lines.append([HEADS[k], group(a), group(b), same])
    return table(["条件", "前", "後", "構成"], lines)


def score(record, stage):
    if (stage["registration"] != record["registration"] or set(stage["companies"]) != set(record["selected"]["all"])
            or stage["date"] != record["date"] or stage["horizon"] not in record["policy"]["horizons"]):
        raise ValueError("初回と追加の比較の対象が異なります")
    etf = stage["benchmark_pct"]
    rates = {k: result["pct"] if result["status"] == "measured" else None for k, result in stage["companies"].items()}
    groups = {k: team_prices.aggregate(names, rates, etf) for k, names in record["selected"].items()}
    for k, reason in record["missing"].items():
        groups[k] = dict(status=reason, members=[], absent=[])
    dates = {record["date"]: dict(groups=groups, benchmark_pct=etf)}
    comparisons = {k: paired(dates, *pair) for k, pair in controls.PAIRS.items()}
    return groups, comparisons


def value(entry):
    return f'{entry["pct"]:+.2f}%' if entry["status"] == "measured" else NOT_SCORED[entry["status"]]


def performance(record, stage):
    groups, comparisons = score(record, stage)
    lines = []
    for label, (a, b) in controls.PAIRS.items():
        result = comparisons[label]["paired"].get(record["date"])
        if not result:
            text = "比較なし"
        elif not result["changed"]:
            text = "同じ構成"
        else:
            text = f'{result["delta"]:+.2f}ポイント'
        lines.append([HEADS[label], value(groups[a]), value(groups[b]), text])
    summary = f'全候補 {value(groups["all"])}　／　1306 {stage["benchmark_pct"]:+.2f}%'
    return (f'<details><summary>{stage["horizon"]}営業日目　{summary}</summary>'
            + table(["条件", "前", "後", "後と前の差"], lines) + "</details>")


def block(reg, record, timeline, origins):
    if (reg["checksum"] != record["registration"] or set(origins) != set(record["selected"]["all"])
            or list(timeline) != record["policy"]["horizons"]):
        raise ValueError("登録していない組み合わせまたは採点日です")
    for n, step in timeline.items():
        if (step["last"] != reg["scheduled"][n-1] or
                ("companies" in step and (step["horizon"] != n or step["first"] != reg["scheduled"][0]))):
            raise ValueError("後日の照合期間が不正です")
    data = "".join(performance(record, stage) for stage in timeline.values() if "companies" in stage)
    if not data:
        data = "<p>まだ採点できる価格がありません。上の取得状況に日程を示しています。</p>"
    stamp = controls.forward.stamp(record["frozen_at"])
    a, b = map(esc, record["models"])
    return f"""<h3>議論で対象が変わった場合の値動き</h3>
    <p>追加の登録は {stamp:%Y/%m/%d %H:%M}（日本時間）。主な比較は5営業日目、補足は1・20営業日目です。</p>
    <p>「単独 → 統括」は追跡対象。「対話」は観測だけの場合と対話も読んだ場合に、強気の仮説への支持を維持した会社です。
    「注目点」はリスク担当の確認先を伏せた場合と見せた場合の統括の追跡対象です。</p>
    <details><summary>寄り付き前に決めた比較対象</summary>{selections(record, origins)}
    <small>指定モデル A　{a}、B　{b}。注目点の比較では、リスクの確認結果と他の担当の初回発言をそろえました。</small></details>
    {data}
    <small>初回の優先候補と分けて計算。各社を均等に扱い、全候補と両群がそろう場合だけ差を算出します。
    同じ構成では選択の差を測れません。条件別の結果を見てから有利な設定を選ぶと、検証をやり直す必要があります。</small>"""
