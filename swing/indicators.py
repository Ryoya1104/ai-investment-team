"""指標の計算（調整後の値段を使う）。i は判断する日の位置で、その日の終値までを使う。"""

from __future__ import annotations

from .bars import Bar


def sma(series: list[Bar], i: int, n: int) -> float | None:
    """i日目までのn日単純移動平均（終値）。足りなければ None。"""
    if i + 1 < n:
        return None
    return sum(b.ac for b in series[i - n + 1 : i + 1]) / n


def prior_high(series: list[Bar], i: int, n: int) -> float | None:
    """i日目の前日までのn日間の高値の最大（i日目は含めない）。"""
    if i < n:
        return None
    return max(b.ah for b in series[i - n : i])


def prior_low(series: list[Bar], i: int, n: int) -> float | None:
    """i日目までのn日間の安値の最小（i日目を含む）。損切りの置き場所に使う。"""
    if i + 1 < n:
        return None
    return min(b.al for b in series[i - n + 1 : i + 1])


def avg_volume(series: list[Bar], i: int, n: int) -> float | None:
    """i日目の前日までのn日間の平均出来高（i日目は含めない）。"""
    if i < n:
        return None
    return sum(b.volume for b in series[i - n : i]) / n


def avg_value(series: list[Bar], i: int, n: int) -> float | None:
    """i日目までのn日間の平均売買代金（円）。"""
    if i + 1 < n:
        return None
    return sum(b.value for b in series[i - n + 1 : i + 1]) / n


def locked_limit(bar: Bar) -> bool:
    """値幅制限に張り付いたとみなす日（高値＝安値）。値幅表を使わない近似。"""
    return bar.h == bar.l
