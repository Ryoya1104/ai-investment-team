"""日足データの形と読み込み。

1本の日足は Bar で表す。値段は2種類持つ。
- raw（o, h, l, c）：当時の実際の値段。株価の上限や株数の計算に使う。
- adj（ao, ah, al, ac）：株式分割などを調整した値段。指標と損益の計算に使う。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class Bar:
    date: str  # YYYY-MM-DD
    code: str  # 5桁
    o: float
    h: float
    l: float
    c: float
    volume: float
    value: float  # 売買代金（円）
    ao: float
    ah: float
    al: float
    ac: float


def _num(x) -> float | None:
    if x is None or x == "":
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def bar_from_jquants(row: dict) -> Bar | None:
    """J-Quants V2 の日足1行を Bar にする。値段がない行（売買なし）は None。"""
    o, h, l, c = (_num(row.get(k)) for k in ("O", "H", "L", "C"))
    if None in (o, h, l, c):
        return None
    factor = _num(row.get("AdjFactor")) or 1.0
    ao, ah, al, ac = (_num(row.get(k)) for k in ("AdjO", "AdjH", "AdjL", "AdjC"))
    if None in (ao, ah, al, ac):
        ao, ah, al, ac = o * factor, h * factor, l * factor, c * factor
    volume = _num(row.get("Vo")) or 0.0
    value = _num(row.get("Va"))
    if value is None:
        value = c * volume
    date = str(row.get("Date", ""))[:10]
    return Bar(date, str(row.get("Code", "")), o, h, l, c, volume, value, ao, ah, al, ac)


def group_by_code(bars: Iterable[Bar]) -> dict[str, list[Bar]]:
    """銘柄ごとに日付順のリストにする。"""
    out: dict[str, list[Bar]] = {}
    for b in bars:
        out.setdefault(b.code, []).append(b)
    for series in out.values():
        series.sort(key=lambda b: b.date)
    return out


def trading_dates(by_code: dict[str, list[Bar]]) -> list[str]:
    """データに出てくる営業日の一覧（日付順）。"""
    return sorted({b.date for series in by_code.values() for b in series})
