"""段階5：出口（IFD（トレイリング）を日足でまねる）。

売り側の決まり（楽天iSPEEDのIFD（トレイリング）を想定）：
- 初期条件：最初の損切り S0 以下になったら成行で売る。
- トレイリング：買った後の最高値から幅 W 下がったら成行で売る。
つまり損切りの値段は max(S0, 最高値 − W) で、上がっても下がらない。

日足では高値と安値のどちらが先か分からないので、2通りの順番で計算する。
- "low_first"：始値、安値、高値、終値の順に損切りを判定する。
- "high_first"：先に高値で損切りを上げてから、安値と比べる。
"""

from __future__ import annotations

from dataclasses import dataclass

from . import indicators as ind
from .bars import Bar


@dataclass(frozen=True)
class StopRule:
    """最初の損切りの置き方。kind は "pct"（買値の何%下）か "low"（直近n日の安値の少し下）。"""

    kind: str
    value: float  # pct: 0.05 なら5%下。low: 日数

    def initial_stop(self, series: list[Bar], signal_i: int, entry: float) -> float | None:
        if self.kind == "pct":
            return entry * (1 - self.value)
        if self.kind == "low":
            lo = ind.prior_low(series, signal_i, int(self.value))
            if lo is None:
                return None
            return lo * 0.995
        raise ValueError(f"unknown stop kind: {self.kind}")

    def label(self) -> str:
        return f"{self.value:.0%}下" if self.kind == "pct" else f"{int(self.value)}日安値の下"


@dataclass(frozen=True)
class Trade:
    code: str
    signal_date: str
    entry_date: str
    entry: float  # 調整後の値段
    exit_date: str
    exit: float
    reason: str  # stop / gap / time / end
    days: int
    initial_stop: float

    @property
    def ret(self) -> float:
        return self.exit / self.entry - 1

    @property
    def risk_r(self) -> float:
        """損益を「最初の損切りまでの幅」何個分かで表す（R倍数）。"""
        risk = self.entry - self.initial_stop
        return (self.exit - self.entry) / risk if risk > 0 else 0.0


def trail_day(stop: float, width: float, opening: float, high: float, low: float,
              close: float, order: str) -> tuple[float, bool]:
    """寄り付きの窓開け判定後。到達した損切り水準と、決済の有無を返す。"""
    stop = max(stop, opening - width)
    if order == "low_first":
        if low <= stop:
            return stop, True
        stop = max(stop, high - width)
        return stop, close <= stop
    if order == "high_first":
        stop = max(stop, high - width)
        return stop, low <= stop
    raise ValueError(order)


def simulate_trailing(
    series: list[Bar],
    signal_i: int,
    stop_rule: StopRule,
    trail_pct: float,
    order: str = "low_first",
    max_days: int | None = 40,
    slippage: float = 0.001,
) -> Trade | None:
    """signal_i 日目の引け後に判断し、翌日の始値で買ったとして出口まで計算する。

    trail_pct は買値に対する割合でトレイル幅（円）を決める（楽天は円で指定するため、買った時点で固定）。
    値幅制限に張り付いた日（高値＝安値で前日より安い）は売れないので翌日に持ち越す。
    """
    if order not in ("low_first", "high_first"):
        raise ValueError(order)
    e = signal_i + 1
    if e >= len(series):
        return None
    entry_bar = series[e]
    prev_close = series[signal_i].ac
    if ind.locked_limit(entry_bar) and entry_bar.ac > prev_close:
        return None  # ストップ高に張り付いて始まった日は買えない
    entry = entry_bar.ao * (1 + slippage)
    s0 = stop_rule.initial_stop(series, signal_i, entry)
    if s0 is None:
        return None
    if s0 >= entry:
        # 買えた直後に損切りの条件に当たっている。IFDの売りがすぐ出るので、ほぼ買値で売れたとする。
        return _trade(series, signal_i, e, e, entry, entry_bar.ao * (1 - slippage), "gap", s0)
    width = entry * trail_pct
    stop = s0
    for k in range(e, len(series)):
        b = series[k]
        prev_c = series[k - 1].ac if k > 0 else b.ac
        locked_down = ind.locked_limit(b) and b.ac < prev_c
        if not locked_down:
            # 1) 始値：前日までの損切りより下で始まったら、始値で売れる
            if k > e and b.ao <= stop:
                return _trade(series, signal_i, e, k, entry, b.ao * (1 - slippage), "gap", s0)
            stop, hit = trail_day(stop, width, entry if k == e else b.ao, b.ah, b.al, b.ac, order)
            if hit:
                return _trade(series, signal_i, e, k, entry, stop * (1 - slippage), "stop", s0)
        if max_days is not None and k - e + 1 >= max_days and not locked_down:
            return _trade(series, signal_i, e, k, entry, b.ac * (1 - slippage), "time", s0)
    last = len(series) - 1
    return _trade(series, signal_i, e, last, entry, series[last].ac * (1 - slippage), "end", s0)


def _trade(series, signal_i, e, k, entry, price, reason, s0) -> Trade:
    return Trade(
        code=series[e].code,
        signal_date=series[signal_i].date,
        entry_date=series[e].date,
        entry=entry,
        exit_date=series[k].date,
        exit=price,
        reason=reason,
        days=k - e + 1,
        initial_stop=s0,
    )
