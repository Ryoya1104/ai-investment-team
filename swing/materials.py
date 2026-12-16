"""段階2：AIに渡す資料（トレンドAIとブレイクアウトAI）を、日足から計算する。

design/ai-judgment-criteria-draft.md（第3版）の4-1・4-2の表のとおり、資料ID・項目名・値を作る。
- 値は調整後の値段で計算し、決まった書き方の文字にする（AIが文字どおりに引用し、プログラムが照合するため）。
  値段は小数1桁、%と倍率は小数2桁、日数と回数は整数、はい・いいえは "true"／"false"。
- 計算できない項目があれば None を返す（AIを呼ばずに「判断できない」と記録する）。
- 上がりすぎの線引きや印は付けない（値だけ）。
数値の既定値（日数など）はすべて研究用の仮条件。
"""

from __future__ import annotations

from dataclasses import dataclass

from . import indicators as ind
from .bars import Bar


@dataclass(frozen=True)
class MaterialParams:
    short_n: int = 25
    long_n: int = 75
    slope_n: int = 5
    long_slope_n: int = 20
    swing_k: int = 5  # 山・谷：前後この日数の中で一番高い（安い）日
    swing_lookback: int = 120  # 山・谷を探す範囲
    window_n: int = 20  # 上昇日と前日以下の日（変わらずを含む）の出来高を比べる日数
    low_n: int = 10
    high_n: int = 60
    volume_n: int = 20
    near_pct: float = 0.02  # 高値の近くまで来たとみなす幅
    ret_n: int = 5


@dataclass(frozen=True)
class Material:
    material_id: str
    field: str
    value: str


def price(x: float) -> str:
    return f"{x:.1f}"


def pct(x: float) -> str:
    return f"{x * 100:.2f}"


def ratio(x: float) -> str:
    return f"{x:.2f}"


def flag(x: bool) -> str:
    return "true" if x else "false"


def _swing_points(series: list[Bar], i: int, k: int, lookback: int, high: bool) -> list[float]:
    """i日目までで確定した山（high=True）または谷の値。前後 k 日の中で一番高い（安い）日。"""
    out = []
    for j in range(max(k, i - lookback), i - k + 1):
        window = series[j - k : j + k + 1]
        v = series[j].ah if high else series[j].al
        if high and v == max(b.ah for b in window):
            out.append(v)
        elif not high and v == min(b.al for b in window):
            out.append(v)
    return out


def _rising(points: list[float]) -> str:
    if len(points) < 3:
        return "too_few"  # 山・谷が3つ見つからない
    a, b, c = points[-3:]
    return flag(a < b < c)


def _days_above(series: list[Bar], i: int, n: int) -> int:
    """終値が n 日移動平均の上にある日が、i日目まで何日続いているか。"""
    d = 0
    for j in range(i, -1, -1):
        s = ind.sma(series, j, n)
        if s is None or series[j].ac <= s:
            break
        d += 1
    return d


def _up_down_volume(series: list[Bar], i: int, n: int) -> float | None:
    if i < n:
        return None
    up, down = [], []
    for j in range(i - n + 1, i + 1):
        (up if series[j].ac > series[j - 1].ac else down).append(series[j].av)
    if not up or not down or sum(down) == 0:
        return None
    return (sum(up) / len(up)) / (sum(down) / len(down))


def _shared(series: list[Bar], i: int, p: MaterialParams) -> tuple[str, str] | None:
    """上がりすぎを見る共通の項目：短い線からの乖離率、直前の上昇率。"""
    s = ind.sma(series, i, p.short_n)
    if not s or i < p.ret_n or not series[i - p.ret_n].ac:
        return None
    return pct(series[i].ac / s - 1), pct(series[i].ac / series[i - p.ret_n].ac - 1)


def trend_materials(series: list[Bar], i: int, p: MaterialParams = MaterialParams()) -> list[Material] | None:
    c = series[i].ac
    s = ind.sma(series, i, p.short_n)
    lng = ind.sma(series, i, p.long_n)
    s_prev = ind.sma(series, i - p.slope_n, p.short_n) if i >= p.slope_n else None
    l_prev = ind.sma(series, i - p.long_slope_n, p.long_n) if i >= p.long_slope_n else None
    low = ind.prior_low(series, i, p.low_n)
    shared = _shared(series, i, p)
    above = _days_above(series, i, p.short_n)
    if None in (s, lng, s_prev, l_prev, low, shared) or not s_prev or not l_prev:
        return None
    udv = _up_down_volume(series, i, p.window_n)
    dev, ret = shared
    return [
        Material("P1", "close", price(c)),
        Material("P1", "sma_short", price(s)),
        Material("P1", "sma_long", price(lng)),
        Material("P1", "short_n", str(p.short_n)),
        Material("P1", "long_n", str(p.long_n)),
        Material("P1", "sma_short_above_long", flag(s > lng)),
        Material("P2", "sma_short_slope_pct", pct(s / s_prev - 1)),
        Material("P2", "slope_n", str(p.slope_n)),
        Material("P3", "sma_long_slope_pct", pct(lng / l_prev - 1)),
        Material("P3", "long_slope_n", str(p.long_slope_n)),
        Material("P4", "dev_sma_short_pct", dev),
        Material("P5", "swing_highs_rising", _rising(_swing_points(series, i, p.swing_k, p.swing_lookback, True))),
        Material("P5", "swing_lows_rising", _rising(_swing_points(series, i, p.swing_k, p.swing_lookback, False))),
        Material("P6", "days_above_sma_short", str(above)),
        Material("P7", "up_down_volume_ratio", "na" if udv is None else ratio(udv)),
        Material("P7", "window_n", str(p.window_n)),
        Material("P8", "recent_low", price(low)),
        Material("P8", "low_n", str(p.low_n)),
        Material("P9", "ret_pct", ret),
        Material("P9", "ret_n", str(p.ret_n)),
    ]


def breakout_materials(series: list[Bar], i: int, p: MaterialParams = MaterialParams()) -> list[Material] | None:
    b = series[i]
    hi = ind.prior_high(series, i, p.high_n)
    av = ind.avg_volume(series, i, p.volume_n)
    shared = _shared(series, i, p)
    if None in (hi, av, shared) or not hi or not av or i < 1 or not series[i - 1].ac:
        return None
    window = series[i - p.high_n : i]
    top = max(k for k, x in enumerate(window) if x.ah == hi)  # 高値を付けた日そのものは数えない
    touches = sum(1 for k, x in enumerate(window) if k != top and x.ah >= hi * (1 - p.near_pct) and x.ac < hi)
    rng = b.ah - b.al
    pos = 0.5 if rng <= 0 else (b.ac - b.al) / rng  # 値幅がない日（張り付き）は真ん中とする
    dev, ret = shared
    return [
        Material("B1", "close", price(b.ac)),
        Material("B1", "prior_high", price(hi)),
        Material("B1", "high_n", str(p.high_n)),
        Material("B2", "breakout_pct", pct(b.ac / hi - 1)),
        Material("B3", "volume_ratio", ratio(b.av / av)),
        Material("B3", "volume_n", str(p.volume_n)),
        Material("B4", "touches_near_high", str(touches)),
        Material("B5", "gap_pct", pct(b.ao / series[i - 1].ac - 1)),
        Material("B6", "close_position", ratio(pos)),
        Material("B7", "dev_sma_short_pct", dev),
        Material("B8", "ret_pct", ret),
        Material("B8", "ret_n", str(p.ret_n)),
    ]


MATERIALS = {"trend": trend_materials, "breakout": breakout_materials}


def render_materials(materials: list[Material], published: str, source: str = "日足") -> str:
    """<materials> の中身。1行ごとに 資料ID・項目名・値・公開時刻・出どころ。"""
    return "\n".join(f"{m.material_id} | {m.field} | {m.value} | {published} | {source}" for m in materials)
