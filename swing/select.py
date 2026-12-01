"""段階1の最後：AIに渡す数の1日の上限（design/backtest-round1-review.md の1-2、提案）。

- 上限を超える日は、観点ごとに枠を等分し、日付から決めた種（シード）の乱数で選ぶ。
- 選ばれなかった銘柄も返す（記録して、AIに見せなかった比較用の組として値動きを見る）。
- 上限の数は未決（Proの利用枠の試しで決める）。
"""

from __future__ import annotations

import hashlib
import random
from typing import Sequence, TypeVar

T = TypeVar("T")


def day_seed(date: str, salt: str = "autovest-step1") -> int:
    """日付から決まる乱数の種。同じ日なら何度計算しても同じ。"""
    return int.from_bytes(hashlib.sha256(f"{salt}:{date}".encode()).digest()[:8], "big")


def cap_by_viewpoint(
    date: str, items: Sequence[T], viewpoints_of, cap: int | None, viewpoint_order: Sequence[str]
) -> tuple[list[T], list[T]]:
    """(選んだもの, 外したもの) を返す。cap が None か、数が上限以下なら全部選ぶ。

    viewpoints_of(item) はその銘柄が当てはまった観点の一覧。枠は viewpoint_order の観点で等分し、
    余った枠は残りから乱数で埋める。複数の観点に当てはまった銘柄は、どの観点の枠でも選ばれうる（重ねては選ばない）。
    """
    items = list(items)
    if cap is None or len(items) <= cap:
        return items, []
    rng = random.Random(day_seed(date))
    order = list(range(len(items)))
    rng.shuffle(order)
    chosen: list[int] = []
    taken: set[int] = set()
    n_vp = len(viewpoint_order)
    base, extra = divmod(cap, n_vp) if n_vp else (0, 0)
    for k, vp in enumerate(viewpoint_order):
        slots = base + (1 if k < extra else 0)
        for idx in order:
            if slots == 0:
                break
            if idx not in taken and vp in viewpoints_of(items[idx]):
                chosen.append(idx)
                taken.add(idx)
                slots -= 1
    for idx in order:  # 枠が埋まらなかった観点の分は、残りから選ぶ
        if len(chosen) >= cap:
            break
        if idx not in taken:
            chosen.append(idx)
            taken.add(idx)
    keep = [items[i] for i in sorted(chosen)]
    cut = [items[i] for i in range(len(items)) if i not in taken]
    return keep, cut
