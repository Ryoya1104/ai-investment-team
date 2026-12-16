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
    av: float = 0.0  # 調整後の出来高
    factor: float = 1.0  # その日の価格調整係数
    exrt: str | None = None  # V2の権利落種類。旧データとRSSは事由なし


def _num(x) -> float | None:
    if x is None or x == "":
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def bar_from_jquants(row: dict) -> Bar | None:
    """J-Quants V2 の日足1行を Bar にする。値段がない行（売買なし）は None。

    調整後の値段は、APIの値を使わず、readjust() で手元のデータ全体から計算し直す
    （取り込んだ時期が違う日のデータで、調整の基準がずれないようにするため）。
    """
    o, h, l, c = (_num(row.get(k)) for k in ("O", "H", "L", "C"))
    if None in (o, h, l, c):
        return None
    factor = _num(row.get("AdjFactor")) or 1.0
    exrt = row.get("ExRT")
    if exrt not in (None, "1", "2", "3") or ("ExRT" in row and exrt is None and factor != 1):
        raise ValueError("日足の権利落種類と調整係数を確認してください")
    volume = _num(row.get("Vo")) or 0.0
    value = _num(row.get("Va"))
    if value is None:
        value = c * volume
    date = str(row.get("Date", ""))[:10]
    return Bar(date, str(row.get("Code", "")), o, h, l, c, volume, value, o, h, l, c, volume, factor, exrt)


def readjust(series: list[Bar]) -> list[Bar]:
    """分割などを調整した値段と出来高を、最新の日を基準に計算し直す（日付順のリストを受け取る）。

    ある日の調整後の値段 ＝ その日の値段 × それより後の日の調整係数の積。
    """
    out = []
    cum = volume_factor = 1.0
    for b in reversed(series):
        out.append(Bar(b.date, b.code, b.o, b.h, b.l, b.c, b.volume, b.value,
                       b.o * cum, b.h * cum, b.l * cum, b.c * cum,
                       b.volume / volume_factor, b.factor, b.exrt))
        cum *= b.factor
        if b.exrt != "3":  # ライツイシューは価格だけを調整する
            volume_factor *= b.factor
    out.reverse()
    return out


def group_by_code(bars: Iterable[Bar]) -> dict[str, list[Bar]]:
    """銘柄ごとに日付順のリストにする。"""
    out: dict[str, list[Bar]] = {}
    for b in bars:
        out.setdefault(b.code, []).append(b)
    for code, series in out.items():
        series.sort(key=lambda b: b.date)
        out[code] = readjust(series)
    return out


def trading_dates(by_code: dict[str, list[Bar]]) -> list[str]:
    """データに出てくる営業日の一覧（日付順）。"""
    return sorted({b.date for series in by_code.values() for b in series})
