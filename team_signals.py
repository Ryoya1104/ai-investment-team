"""研究用に照合済みの資料を定型の比較文に変換する。原文や数値を外へ渡さない。"""
from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal
import re

from light_results import FLAGS
from swing.forward import JST
from swing.indicators import sma
from swing.materials import breakout_materials, trend_materials
from team_review import screen

FAMILY = {"trend": "日足", "breakout": "日足", "rebound": "日足",
          "fundamental": "決算", "news": "決算"}
# 正負は比較の方向だけを表す。出来高や発表の有無から値動きの方向は決めない。
ITEMS = {
    "T1": ("trend", "終値と25日線", "終値が25日線を下回る", "終値と25日線が同水準", "終値が25日線を上回る"),
    "T2": ("trend", "平均線の並び", "25日線が75日線を下回る", "平均線は同水準", "25日線が75日線を上回る"),
    "T3": ("trend", "25日線の傾き", "25日線は5日前比で低下", "25日線は5日前比で横ばい", "25日線は5日前比で上昇"),
    "T4": ("trend", "75日線の傾き", "75日線は20日前比で低下", "75日線は20日前比で横ばい", "75日線は20日前比で上昇"),
    "T5": ("trend", "上昇日の商い", "上昇日の平均出来高が下落日未満", "上昇日と下落日の平均出来高は同水準",
           "上昇日の平均出来高が下落日超"),
    "B1": ("breakout", "高値更新", "終値は前日までの60日高値未満", "終値は前日までの60日高値と同水準",
           "終値が前日までの60日高値超"),
    "B2": ("breakout", "当日の商い", "出来高は前日までの20日平均未満", "出来高は前日までの20日平均並み",
           "出来高が前日までの20日平均超"),
    "B3": ("breakout", "引けの位置", "終値は当日値幅の下半分", "終値は当日値幅の中央付近か値幅なし",
           "終値は当日値幅の上半分"),
    "R1": ("rebound", "押し目からの戻り", "終値が前日の25日線以下", "安値が前日の25日線を上回り接触なし",
           "安値が前日の25日線以下で終値は同線を回復"),
    "R2": ("rebound", "直近の方向", "終値は5日前比で低下", "終値は5日前比で同水準", "終値は5日前比で上昇"),
    "F1": ("fundamental", "売上高の伸び", "前年同期比で減収", "前年同期比で売上高は横ばい", "前年同期比で増収"),
    "F2": ("fundamental", "営業利益の伸び", "前年同期比で営業減益", "前年同期比で営業利益は横ばい", "前年同期比で営業増益"),
    "F3": ("fundamental", "営業キャッシュフロー", "営業CFは負", "営業CFはゼロ", "営業CFは正"),
    "F4": ("fundamental", "通期営業利益予想の変化", "前回の会社予想から下方修正", "前回の会社予想と同額",
           "前回の会社予想から上方修正"),
    "F5": ("fundamental", "決算の比較可能性", "", "会計方針変更などの注記あり。比較への影響は未確認", ""),
}
RELEASES = {"決算短信": "N1", "業績予想修正": "N2", "配当予想修正": "N3"}
for title, key in RELEASES.items():
    ITEMS[key] = ("news", "決算関連開示", "", f"直近7暦日に{title}を確認。本文・理由は未確認", "")
GAPS = {
    "no_period": "前年同期の資料不足", "no_recent": "直近7暦日の対象開示なし",
    "growth_unavailable": "前年同期比が未確認", "day_unconfirmed": "当日分未確認",
    "unknown_type": "開示の種類が未確認", "price_unavailable": "日足の項目不足",
    "insufficient": "資料不足",
}


# 旧試行の文面は ITEMS のまま再現する。新しい実測資料は変わらずを含む。
VOLUME = ("上昇日の平均出来高が下落・変わらずの日の平均未満",
          "上昇日と下落・変わらずの日の平均出来高は同水準",
          "上昇日の平均出来高が下落・変わらずの日の平均超")


def describe(key, sign, *, include_flat=False, forecast=False):
    if type(sign) is not int or sign not in (-1, 0, 1) or key not in ITEMS or not ITEMS[key][sign + 3]:
        raise ValueError("比較の種類が不正です")
    if key == "T5" and include_flat:
        return VOLUME[sign + 1]
    if key == "F4" and forecast:
        return "通期営業利益の会社予想は同一年度の前回公表比で" + ("下方修正", "同額", "上方修正")[sign + 1]
    return ITEMS[key][sign + 3]


def family(key):
    return FAMILY[ITEMS[key][0]]


def direction(value, base=0):
    if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError("比較資料の値が不正です")
    number = Decimal(value)
    return (number > base) - (number < base)


def trend_signs(f):
    signs = dict(T1=direction(f["close"], Decimal(f["sma_short"])),
                 T2=direction(f["sma_short"], Decimal(f["sma_long"])),
                 T3=direction(f["sma_short_slope_pct"]), T4=direction(f["sma_long_slope_pct"]))
    if f["up_down_volume_ratio"] != "na":
        signs["T5"] = direction(f["up_down_volume_ratio"], 1)
    return signs


def prices(role, series, materials):
    factory = trend_materials if role == "trend" else breakout_materials
    fields = factory(series, len(series) - 1)
    if not fields or [asdict(m) for m in fields] != materials:
        raise ValueError("日足から再現した比較資料と異なります")
    return price_signs(role, fields)


def price_signs(role, fields):
    if role not in ("trend", "breakout") or not fields:
        raise ValueError("比較できる日足の担当がありません")
    f = {m.field: m.value for m in fields}
    if role == "trend":
        return trend_signs(f)
    return dict(B1=direction(f["close"], Decimal(f["prior_high"])), B2=direction(f["volume_ratio"], 1),
                B3=direction(f["close_position"], Decimal("0.5")))


def financials(materials, at):
    f = {m["field"]: m["value"] for m in materials}
    received = datetime.fromisoformat(f["received_at"])
    if len(f) != len(materials) or received.tzinfo is None or received > at:
        raise ValueError("業績資料の受信時点または項目が不正です")
    for k in ("filed_at", "prior_filed_at", "forecast_filed_at", "previous_forecast_at"):
        if k in f and datetime.fromisoformat(f[k]).replace(tzinfo=JST) > received:
            raise ValueError("受信後の決算が含まれています")
    signs = dict(F1=direction(f["sales_growth_pct"]), F2=direction(f["op_growth_pct"]))
    if f["cfo_yen"] != "未確認":
        signs["F3"] = direction(f["cfo_yen"])
    if FLAGS.keys() & f.keys():
        signs["F5"] = 0
    if "forecast_change_yen" in f:
        signs["F4"] = direction(f["forecast_change_yen"])
    return signs


def releases(materials, at, day):
    grouped = {}
    for m in materials:
        row = grouped.setdefault(m["material_id"], {})
        if m["field"] in row:
            raise ValueError("開示資料の項目が重複しています")
        row[m["field"]] = m["value"]
    signs = {}
    for row in grouped.values():
        published, received = (datetime.fromisoformat(row[k]) for k in ("published", "received"))
        if (not published.tzinfo or not received.tzinfo or not published <= received <= at
                or not 0 <= (day - published.astimezone(JST).date()).days < 7
                or row["headline"] not in RELEASES):
            raise ValueError("開示の種類または時点が不正です")
        signs[RELEASES[row["headline"]]] = 0
    return signs


def prepare(label, day, cutoff, parts, series, schedule, budget):
    at = datetime.fromisoformat(cutoff)
    dates = [b.date for b in series]
    needed = set(FAMILY) - {"rebound"}
    if (not re.fullmatch("S[0-9]{2}", label) or not at.tzinfo or day > at.astimezone(JST).date().isoformat()
            or not dates or dates[-1] != day or dates != sorted(set(dates)) or len({b.code for b in series}) != 1
            or len(parts) != len(needed) or {r["role"] for r in parts} != needed):
        raise ValueError("対象・担当または日足の時点が不正です")
    signals, missing = {}, {}
    for row in parts:
        role, materials = row["role"], row["materials"]
        if row["decision_time"] != cutoff or row["label"] != label:
            raise ValueError("異なる候補または時点の資料です")
        if row["status"] == "held" and not materials:
            reason = row["reason"]
            missing[role] = reason if reason in GAPS else "insufficient"
        elif row["status"] != "prepared" or not materials:
            raise ValueError("担当の準備状態が不正です")
        elif role in ("trend", "breakout"):
            signals.update(prices(role, series, materials))
        elif role == "fundamental":
            signals.update(financials(materials, at))
        else:
            signals.update(releases(materials, at, date.fromisoformat(day)))
    if len(series) >= 26:
        short = sma(series, len(series) - 2, 25)
        last = series[-1]
        signals["R1"] = -1 if last.ac <= short else int(last.al <= short)
        signals["R2"] = direction(f"{(last.ac / series[-6].ac - 1) * 100:.2f}")
    else:
        missing["rebound"] = "insufficient"
    scheduled = None if schedule in ("発表日未定", "予定未確認") else date.fromisoformat(schedule)
    check = screen(series, at.astimezone(JST).date(), scheduled, budget)
    return dict(signals=signals, missing=missing, screen=check)
