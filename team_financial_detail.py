"""当初の日足・決算の判定を保ち、金額で分かる損益の転換と修正項目を別に確認する。"""
from __future__ import annotations

from datetime import datetime
from html import escape as esc

import light_changes
import light_finance as finance
import light_results as results
import team_filing_origins as original
import team_partial_finance as amounts

FORECAST = {"FOP": "FNP", "NxFOP": "NxFNp", "FNCOP": "FNCNP"}
NAMES = {"OP": "営業損益", "NP": "最終損益"}
CAUTION = "前年同期を含む年度の別の累計期間で公表額に差。前年同期の比較には原文の確認が必要"


def related_updates(rows, earlier):
    """別の期間の再公表は手掛かり。比較対象の訂正と断定したり金額を移したりしない。"""
    groups = {}
    for r in rows:
        if (not results.STATEMENT.fullmatch(r["DocType"]) or r.get("CurPerEn") == earlier["CurPerEn"]
                or any(r.get(k) != earlier[k] for k in ("CurFYSt", "CurFYEn"))
                or finance.basis(r) != finance.basis(earlier)):
            continue
        try:
            results.check_period(r)
        except (TypeError, ValueError, KeyError):
            continue
        for field in ("Sales", "OP"):
            try:
                value = results.yen(r.get(field))
            except ValueError:
                continue
            if value is not None:
                key = (r["CurPerEn"], r["CurPerType"], field)
                groups.setdefault(key, []).append((results.release(r), value))
    changed = set()
    for (end, _, field), items in groups.items():
        if (len({v for _, v in items}) > 1 and max(t for t, _ in items) > results.release(earlier)):
            changed.add((end, field))
    return [dict(end=end, field=field) for end, field in sorted(changed)]


def forecast_value(rows, item, year):
    row, = [r for r in rows if r["DiscNo"] == item["source"]["DiscNo"]]
    if results.document(row) != item["source"] or finance.fiscal(row) != year:
        raise ValueError("通期予想の対象年度や資料が一致しません")
    field = item["field"]
    if results.yen(row.get(field)) != item["op"]:
        raise ValueError("通期営業利益の会社予想が一致しません")
    try:
        net = results.yen(row.get(FORECAST[field]))
    except ValueError:
        net = None
    return dict(OP=item["op"], NP=net)


def revision(rows, outlook):
    if "delta" not in outlook:
        return {}
    year = outlook["start"], outlook["end"]
    before, after = [forecast_value(rows, item, year) for item in (outlook["previous"], outlook)]
    if after["OP"] - before["OP"] != outlook["delta"]:
        raise ValueError("通期営業損益予想の増減が当初の記録と異なります")
    formats = ["業績予想修正" if x["source"]["DocType"] == "EarnForecastRevision" else "決算短信"
               for x in (outlook["previous"], outlook)]
    differences = {}
    for key, title in NAMES.items():
        prior, latest = before[key], after[key]
        if prior is None or latest is None:
            continue
        term = "上方修正" if latest > prior else "下方修正" if latest < prior else "前回と同額"
        stage = "赤字" if latest < 0 else "黒字" if latest > 0 else "損益ゼロ"
        differences[key] = dict(fact=f"通期の{title}予想は{term}（{stage}予想）", prior=prior, current=latest)
    return dict(start=year[0], end=year[1], pairs=differences, formats=formats,
                previous=original.published(outlook["previous"]["source"]).isoformat(),
                current=original.published(outlook["source"]).isoformat())


def inspect(day, at, daily, entry, rows, stored, code):
    material, facts = original.evidence(day, at, daily, entry, rows, stored, code)
    if daily != "observed" or not facts:
        return {}
    actual = amounts.inspect(entry, material.get("reason"), at)
    data = {}
    if actual["state"] in ("partial", "prepared"):
        pair = {}
        for key, item in actual["measures"].items():
            pair[key] = dict(fact=item["fact"], prior=entry["previous"][key], current=entry["current"][key])
        data["actual"] = dict(pairs=pair, period=entry["current"]["CurPerEn"],
                              partial=actual["state"] == "partial", flags=actual["current"],
                              published=[entry[k]["DiscDate"] for k in ("previous", "current")],
                              check=related_updates(rows, entry["previous"]))
    if actual["reason"] == "basis_changed":
        data["basis"] = "会計基準か連結区分が異なり、前年同期の実績とは比較保留"
    update = revision(rows, facts["outlook"])
    if update:
        data["revision"] = update
    return data


def observe(root, record, entry, stored, code):
    day = record["date"]
    rows = light_changes.received_rows(root, day, record, entry)
    at = datetime.fromisoformat(record["reviewed"])
    return inspect(day, at, record["daily"]["status"], entry, rows, stored, code)


def phrases(data):
    """相互質問用の補足。時刻、金額、会社・開示の識別子は含めない。"""
    words = {}
    if "actual" in data:
        item = data["actual"]
        words["前年同期と金額比較"] = [row["fact"] for row in item["pairs"].values()]
        if item["check"]:
            words["比較の注意"] = CAUTION
        if item["partial"]:
            words["増減率"] = "少なくとも一つの率は不明。記載の金額で比較できた項目だけを使う"
        if item["flags"]:
            words["当期の注記"] = [results.FLAGS[k] for k in item["flags"]]
    if "basis" in data:
        words["前年同期と金額比較"] = [data["basis"]]
    if "revision" in data:
        items = data["revision"]["pairs"]
        words["同じ年度の会社予想"] = [row["fact"] for row in items.values()]
        if "NP" not in items:
            words["最終損益予想"] = "前回と今回を照合できず"
    return words


def render(data):
    if not data:
        return ""
    lines = []
    for field in ("actual", "revision"):
        if field not in data:
            continue
        item = data[field]
        if field == "actual":
            title = item["period"]+" 期末までの実績（公表 "+" → ".join(item["published"])+"）"
            if item["check"]:
                lines.append("<b>"+esc(CAUTION)+"</b>")
                for row in item["check"]:
                    field = "営業損益" if row["field"] == "OP" else "売上高"
                    lines.append("比較先とは別の期間　"+esc(row["end"])+" 期末までの"+field)
            lines.append("当時の受信資料に基づく比較。発表後の訂正は反映されていない場合があります。")
        else:
            first, second = item["formats"]
            title = (item["end"]+" 通期予想（公表 "+item["previous"][:10]+" "+first+" → "
                     +item["current"][:10]+" "+second+"）")
        lines.append(f"<b>{esc(title)}</b>")
        for pair in item["pairs"].values():
            text = esc(pair["fact"])
            if None not in (pair["prior"], pair["current"]):
                text += f'　{pair["prior"]:,}円 → {pair["current"]:,}円'
            lines.append(text)
        if field == "revision" and "NP" not in item["pairs"]:
            lines.append("最終損益予想は比較保留")
        if field == "actual" and item["flags"]:
            lines.append("当期の注記　"+"・".join(esc(results.FLAGS[k]) for k in item["flags"]))
    if "basis" in data:
        lines.insert(0, esc(data["basis"]))
    return '<details class="amounts"><summary>金額の補足（当初の判定は保持）</summary><small>' + (
        "<br>".join(lines)+"</small></details>")
