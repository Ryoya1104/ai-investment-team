"""買うタイミングの違いを比べる（研究用。数値はすべて仮）。

シグナルの日の引け後に判断し、次のどれかで買う。
- "open"：翌日の寄り付き（今のやり方）
- "no_gap"：翌日の寄り付きで買うが、シグナルの日の終値より value 以上高く始まったら見送る（飛びつかない）
- "pullback"：シグナルの日の終値より value 下に指値を置き、days 日のうちに安値が届いたら買う（押し目を待つ）。
  始値がすでに指値より下なら、始値で買えたとする。届かなければ買わない。

買った後は、買った日を1日目として h 営業日目の終値までの上昇率を見る（売り方の影響を混ぜないため）。
"""

from __future__ import annotations

import random
import statistics
from dataclasses import dataclass

from . import indicators as ind
from .bars import Bar


@dataclass(frozen=True)
class EntryRule:
    kind: str  # "open" / "no_gap" / "pullback"
    value: float = 0.0
    days: int = 1

    def label(self) -> str:
        if self.kind == "open":
            return "翌日の寄り付き"
        if self.kind == "no_gap":
            return f"寄り付きが{self.value:.0%}以上高ければ見送り"
        if self.kind == "pullback":
            return f"終値の{self.value:.0%}下に指値（{self.days}日）"
        raise ValueError(self.kind)


def fill(series: list[Bar], i: int, rule: EntryRule, slippage: float = 0.001) -> tuple[int, float] | None:
    """(買った日の位置, 調整後の買値) を返す。買えなければ None。"""
    e = i + 1
    if e >= len(series):
        return None
    ref = series[i].ac
    if rule.kind in ("open", "no_gap"):
        b = series[e]
        if ind.locked_limit(b) and b.ac > ref:
            return None  # ストップ高に張り付いて始まった日は買えない
        if rule.kind == "no_gap" and b.ao > ref * (1 + rule.value):
            return None
        return e, b.ao * (1 + slippage)
    if rule.kind == "pullback":
        limit = ref * (1 - rule.value)
        for k in range(e, min(e + rule.days, len(series))):
            b = series[k]
            if b.al <= limit:
                return k, min(b.ao, limit)
        return None
    raise ValueError(rule.kind)


def hold_return(series: list[Bar], k: int, price: float, h: int, data_end: str | None) -> tuple[float, int] | None:
    """k日目に price で買い、k日目を1日目として h 日目の終値までの上昇率。途中で上場廃止なら最後の終値。"""
    x = k + h - 1
    if x >= len(series):
        if data_end is not None and series[-1].date < data_end:
            x = len(series) - 1
        else:
            return None
    return series[x].ac / price - 1, x


@dataclass
class EntryResult:
    rule: str
    tried: int  # 買おうとした回数
    filled: int  # 買えた回数
    excess: list[float]  # 買えた取引の、同じ日数のETFとの差
    rnd_tried: int
    rnd_filled: int
    rnd_excess: list[float]

    def row(self) -> dict:
        def mean(v):
            return statistics.fmean(v) if v else None

        return {
            "rule": self.rule,
            "fill_rate": self.filled / self.tried if self.tried else 0.0,
            "n": len(self.excess),
            "mean": mean(self.excess),
            "median": statistics.median(self.excess) if self.excess else None,
            "win": sum(x > 0 for x in self.excess) / len(self.excess) if self.excess else 0.0,
            "rnd_fill_rate": self.rnd_filled / self.rnd_tried if self.rnd_tried else 0.0,
            "rnd_mean": mean(self.rnd_excess),
        }


def _excess(series, k, price, h, bench, data_end, bench_return):
    hr = hold_return(series, k, price, h, data_end)
    if hr is None:
        return None
    r, x = hr
    br = bench_return(bench, series[k].date, series[x].date)
    if br is None:
        return None
    return r - br


def study_entries(by_code, signals, eligible, bench, rules: list[EntryRule], h: int = 20, seed: int = 7,
                  viewpoint: str | None = None) -> list[EntryResult]:
    """E：買い方ごとに、シグナルの銘柄と、同じ日に無作為に選んだ銘柄を、同じ買い方で比べる。"""
    from .backtest import bench_return  # 循環を避ける

    data_end = max((ser[-1].date for ser in by_code.values() if ser), default=None)
    sigs = [s for s in signals if viewpoint is None or viewpoint in s.viewpoints]
    out = []
    for rule in rules:
        rng = random.Random(seed)
        res = EntryResult(rule.label(), 0, 0, [], 0, 0, [])
        for s in sigs:
            series = by_code[s.code]
            res.tried += 1
            f = fill(series, s.i, rule)
            if f is not None:
                res.filled += 1
                ex = _excess(series, f[0], f[1], h, bench, data_end, bench_return)
                if ex is not None:
                    res.excess.append(ex)
            pool = eligible.get(s.date)
            if not pool:
                continue
            code, i = rng.choice(pool)
            rs = by_code[code]
            res.rnd_tried += 1
            f = fill(rs, i, rule)
            if f is not None:
                res.rnd_filled += 1
                ex = _excess(rs, f[0], f[1], h, bench, data_end, bench_return)
                if ex is not None:
                    res.rnd_excess.append(ex)
        out.append(res)
    return out


def entry_profile(by_code, signals, eligible, seed: int = 7, viewpoint: str | None = None) -> dict:
    """買う時点の様子：直前5日の上昇率と、翌日の寄り付きの窓（シグナルと無作為）。"""
    rng = random.Random(seed)

    def prof(series, i):
        if i < 5 or i + 1 >= len(series):
            return None
        return series[i].ac / series[i - 5].ac - 1, series[i + 1].ao / series[i].ac - 1

    sig, rnd = [], []
    for s in signals:
        if viewpoint is not None and viewpoint not in s.viewpoints:
            continue
        p = prof(by_code[s.code], s.i)
        if p:
            sig.append(p)
        pool = eligible.get(s.date)
        if pool:
            code, i = rng.choice(pool)
            p = prof(by_code[code], i)
            if p:
                rnd.append(p)

    def avg(v, j):
        return statistics.fmean(x[j] for x in v) if v else 0.0

    return {"sig_run5": avg(sig, 0), "sig_gap": avg(sig, 1), "rnd_run5": avg(rnd, 0), "rnd_gap": avg(rnd, 1),
            "n": len(sig)}
