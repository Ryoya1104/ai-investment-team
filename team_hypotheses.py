"""当初の強気の根拠が終値で見直し条件に触れたかを日ごとに点検する。"""
from __future__ import annotations

from decimal import Decimal
import math

from swing.bars import readjust
from swing.indicators import prior_high
from swing.materials import MaterialParams, price, trend_materials
import team_exchange as ex
from team_signals import direction, trend_signs


def sign_at(bars, claim, origin, index):
    # その日の終了までに適用された調整だけを使う。初日の高値には判定日を含めない。
    current = readjust(bars[:index + 1])
    if claim == "B1":
        high = prior_high(current, origin, MaterialParams().high_n)
        if high is None:
            raise ValueError("元の高値を再計算できません")
        return direction(price(current[-1].ac), Decimal(price(high)))
    fields = trend_materials(current, index)
    if not fields:
        raise ValueError("移動平均の資料が不足しています")
    return trend_signs({m.field: m.value for m in fields})[claim]


def trace(series, code, claim, origin_day, sessions):
    if claim == ex.SKIP:
        return dict(status="no_claim")
    if claim not in ex.CHECKS:
        raise ValueError("初回の強気の根拠が不正です")
    if claim.startswith("F"):
        return dict(status="needs_filing")
    if series is None:
        return dict(status="missing")
    dates = [b.date for b in series]
    offset = len(series) - len(sessions) - 1
    if (not sessions or offset < 0 or dates[offset:] != [origin_day, *sessions] or dates != sorted(set(dates))
            or any(b.code != code for b in series)
            or any(not math.isfinite(x) or x <= 0 for b in series for x in (b.c, b.h, b.factor))):
        raise ValueError("見直し条件の点検期間または銘柄と日足が不正です")
    if sign_at(series, claim, offset, offset) != 1:
        raise ValueError("初回の根拠を日足から再現できません")
    first, current = None, None
    for i in range(offset + 1, len(series)):
        current = sign_at(series, claim, offset, i)
        if first is None and current <= 0:
            first = dates[i]
    status = "maintained" if first is None else ("recovered" if current > 0 else "review")
    return dict(status=status, first=first, last=dates[-1])


def inspect(reg, horizon, market):
    sessions = reg["scheduled"][:horizon]
    return {k: trace(market.get(row["code"]), row["code"], row["claim"], reg["date"], sessions)
            for k, row in reg["initial"]["rows"].items()}
