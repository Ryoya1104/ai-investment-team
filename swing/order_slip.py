"""段階8：注文票（楽天iSPEEDの IFD（トレイリング）を1回で入れる形）。

本人が iSPEED に手で入れる値を、1銘柄ずつ作る。注文の形は【決定】（IFD（トレイリング）で1回）。
- 買い：現物買い、特定口座、指値、当日中。
- 売り（買えたら自動で入る）：
  - 初期条件：最初の損切りの値段以下になったら成行で売る。
  - トレイリング条件：「損切り＋トレイル幅」の値段になったらトレイリングを始め、高値からトレイル幅だけ下がったら成行で売る。

値段は東証の呼値（値段の刻み）に合わせる。TOPIX500の銘柄はもっと細かい刻みも使えるが、
ふつうの刻み（3,000円以下は1円）はTOPIX500の刻みでもそのまま使えるので、どの銘柄もふつうの刻みに合わせる。
表は JPX「呼値の単位」（https://www.jpx.co.jp/equities/trading/domestic/07.html、2026年8月6日更新の版）の「その他の銘柄」の列。
2027年3月1日から、銘柄ごとの売買の多さで刻みを決める形に変わる予定（同じページ）。その前に表を見直す。
丸める向きは、損が決まりより大きくならない側にする（買いの指値は下へ、損切りは上へ、トレイル幅は下へ）。
トレイル幅も、その銘柄の値段（指値）の刻みの倍数にする（iSPEEDが刻み外の幅を受け付けるかは未確認）。
株数は丸めたあとの値段で計算し直す。数値の既定値は研究用の仮条件。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .sizing import SizingParams, shares

# 東証のふつうの呼値の単位（上限の値段, 刻み）。TOPIX500 以外の銘柄の表。
TICKS: tuple[tuple[float, float], ...] = (
    (3_000, 1),
    (5_000, 5),
    (30_000, 10),
    (50_000, 50),
    (300_000, 100),
    (500_000, 500),
    (3_000_000, 1_000),
    (5_000_000, 5_000),
    (30_000_000, 10_000),
    (50_000_000, 50_000),
    (math.inf, 100_000),
)


def tick(price: float) -> float:
    """その値段の呼値の単位。"""
    for upper, t in TICKS:
        if price <= upper:
            return t
    return TICKS[-1][1]


def round_down(price: float) -> float:
    t = tick(price)
    return math.floor(price / t + 1e-9) * t


def round_up(price: float) -> float:
    t = tick(price)
    v = math.ceil(price / t - 1e-9) * t
    # 刻みの境目をまたいだら、上の帯の刻みで合わせ直す
    t2 = tick(v)
    return math.ceil(v / t2 - 1e-9) * t2


@dataclass(frozen=True)
class OrderSlip:
    code: str  # 4桁（iSPEEDに入れる形）
    name: str
    shares: int
    limit: float  # 買いの指値
    stop: float  # 初期条件：この値段以下で成行売り
    trail_start: float  # トレイリングを始める値段
    trail_width: float  # 高値からこの幅だけ下がったら成行売り
    max_loss_yen: float  # 指値で買って損切りで売れたときの損（手数料・値段のずれは含まない）

    def lines(self) -> list[str]:
        """本人が iSPEED の入力画面の順に見る形。"""
        return [
            f"■ {self.code} {self.name}",
            "IFD（トレイリング）で1回入れる",
            "【買い】",
            f"  取引：現物買い　口座：特定口座（NISAでないこと）",
            f"  株数：{self.shares:,}株",
            f"  価格：指値 {fmt(self.limit)}円　期間：当日中",
            "【売り（買えたら自動で入る）】",
            f"  初期条件：{fmt(self.stop)}円以下になったら成行で売る",
            f"  トレイリング条件：{fmt(self.trail_start)}円になったら開始、高値から{fmt(self.trail_width)}円下がったら成行で売る",
            f"  株数：{self.shares:,}株",
            f"指値で買って損切りで売れたときの損：約{self.max_loss_yen:,.0f}円（手数料は含まない。持っている間に朝大きく下げて始まると、これより大きくなることがある）",
        ]


def fmt(x: float) -> str:
    return f"{x:,.0f}" if float(x).is_integer() else f"{x:,.1f}"


def make_slip(code: str, name: str, limit: float, stop: float, trail_width: float, cash_yen: float,
              sp: SizingParams = SizingParams()) -> OrderSlip | None:
    """注文票を作る。値段は当時の実際の値段（円）。決まり（損失・資金・100株単位）を満たさなければ None。"""
    lim = round_down(limit)
    st = round_up(stop)
    if st >= lim:
        return None
    t = tick(lim)
    width = math.floor(trail_width / t + 1e-9) * t  # 幅も、その銘柄の値段の刻みに合わせる
    if width <= 0:
        return None
    n = shares(lim, st, cash_yen, sp)
    if n < sp.lot:
        return None
    start = round_up(st + width)
    code4 = code[:-1] if len(code) == 5 and code.endswith("0") else code
    return OrderSlip(code4, name, n, lim, st, start, width, n * (lim - st))
