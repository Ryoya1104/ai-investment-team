"""段階1：一次絞り込み（共通の除外と、観点ごとの拾い方）。

既定値は研究用の仮条件。docs/FLOW.md と project-files の design/filter-criteria-proposal.md を参照。
"""

from __future__ import annotations

from dataclasses import dataclass

from . import indicators as ind
from .bars import Bar


@dataclass(frozen=True)
class ScreenParams:
    capital_yen: float = 300_000  # 資金（暫定）。100株で超える銘柄を外す
    # 100株で損失の上限に収まるかの最低限の確認（design/backtest-round1-review.md の1-1、提案）。
    # 絞り込み用の損切りを買値の何%下に置くか（研究用の仮の値）。None なら確かめない。
    screen_stop_pct: float | None = 0.05
    risk_fraction: float = 0.02  # 1回の損失は資金の約2%（暫定）
    lot: int = 100
    # 上がりすぎの除外（研究用、backtest/timing-check.md の5章）。終値が短い移動平均より何割以上高ければ外すか。
    # None なら外さない。シグナルの最初の日の判定のあとで外す（外した銘柄を翌日以降に拾い直さない）。
    max_dev_sma: float | None = None
    min_price: float = 100  # とても安い株を外す線（仮）
    min_avg_value: float = 50_000_000  # 20日平均の売買代金の下限（仮）
    value_days: int = 20
    min_history: int = 80  # 75日線に要る日数＋余裕
    # トレンド（仮）
    short_ma: int = 25
    long_ma: int = 75
    slope_days: int = 5
    # ブレイクアウト（仮）
    breakout_days: int = 60
    volume_days: int = 20
    volume_ratio: float = 1.0


def common_exclusion(series: list[Bar], i: int, p: ScreenParams) -> str | None:
    """外す理由を返す。外さないなら None。"""
    b = series[i]
    if i + 1 < p.min_history:
        return "日足が足りない"
    if b.c * p.lot > p.capital_yen:
        return "100株で資金を超える"
    if p.screen_stop_pct is not None and b.c * p.screen_stop_pct * p.lot > p.capital_yen * p.risk_fraction:
        return "100株で損失の上限を超える"
    if b.c < p.min_price:
        return "株価が安すぎる"
    if b.volume <= 0:
        return "売買なし"
    if ind.locked_limit(b):
        return "値幅制限に張り付き"
    v = ind.avg_value(series, i, p.value_days)
    if v is None or v < p.min_avg_value:
        return "売買代金が少ない"
    return None


def is_trend(series: list[Bar], i: int, p: ScreenParams) -> bool:
    s = ind.sma(series, i, p.short_ma)
    s_prev = ind.sma(series, i - p.slope_days, p.short_ma) if i >= p.slope_days else None
    lng = ind.sma(series, i, p.long_ma)
    if None in (s, s_prev, lng):
        return False
    return series[i].ac > s and s > s_prev and s > lng


def is_breakout(series: list[Bar], i: int, p: ScreenParams) -> bool:
    hi = ind.prior_high(series, i, p.breakout_days)
    av = ind.avg_volume(series, i, p.volume_days)
    if hi is None or av is None or av <= 0:
        return False
    return series[i].ac > hi and series[i].av > av * p.volume_ratio


VIEWPOINTS = {"trend": is_trend, "breakout": is_breakout}


def overheated(series: list[Bar], i: int, p: ScreenParams) -> bool:
    """終値が短い移動平均（25日線）から max_dev_sma 以上、上に離れているか。"""
    if p.max_dev_sma is None:
        return False
    s = ind.sma(series, i, p.short_ma)
    return s is not None and s > 0 and series[i].ac / s - 1 > p.max_dev_sma


def screen_day(series: list[Bar], i: int, p: ScreenParams) -> list[str]:
    """i日目に当てはまった観点の一覧（共通の除外に当たれば空）。"""
    if common_exclusion(series, i, p) is not None:
        return []
    return [name for name, rule in VIEWPOINTS.items() if rule(series, i, p)]
