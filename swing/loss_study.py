"""模擬口座の損益分解と、運用設定に影響しない比較条件。"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

from .indicators import sma


def market_gate(bench, records):
    indices = {b.date: i for i, b in enumerate(bench)}
    result = []
    for rec in records:
        i = indices[rec.date]
        avg = sma(bench, i, 25)
        if avg is None or not math.isfinite(avg) or avg <= 0:
            raise ValueError("相場条件の比較には基準ETFの25営業日分の終値が必要です")
        result.append(rec if bench[i].ac > avg else replace(rec, picks=[]))
    return result


def variants(groups, bench, bases):
    """親口座を残し、各条件と対照の対応を返す。"""
    single, parents = set(), {}
    expanded = dict(groups)
    for base in bases:
        rows = groups[base]
        gated = market_gate(bench, rows)
        for suffix, recs, block in (("同一銘柄の追加なし", rows, True),
                                    ("相場条件", gated, False), ("両方", gated, True)):
            name = base + "・" + suffix
            expanded[name] = recs
            parents[name] = base
            if block:
                single.add(name)
    return expanded, single, parents


@dataclass
class Breakdown:
    wins: float = 0
    losses: float = 0
    mark: float = 0
    split: float = 0
    income: float = 0
    expense: float = 0
    additions: int = 0

    @property
    def net(self):
        return self.wins + self.losses + self.mark + self.split + self.income - self.expense

    def describe(self):
        return (f"決済益 {self.wins:+,.0f}円、決済損 {self.losses:+,.0f}円、"
                f"未決済 {self.mark:+,.0f}円、分割打切り {self.split:+,.0f}円、"
                f"配当 {self.income:+,.0f}円、費用 {self.expense:,.0f}円、追加約定 {self.additions}件")


def breakdown(account, costs, payments, *, ai=False):
    """配当加算後・費用控除前の口座を、個別の約定から検算する。"""
    out = Breakdown(expense=costs.estimate(account, ai=ai))
    until = {}
    for trade in account.trades:
        r = trade.result
        if not r.filled:
            continue
        if until.get(trade.code, "") > trade.signal_date:
            out.additions += 1
        until[trade.code] = max(until.get(trade.code, ""), r.exit_date)
        pnl = (r.exit_price - r.fill_price) * trade.shares
        if r.reason == "open":
            out.mark += pnl
        elif r.reason == "split":
            out.split += pnl
        elif pnl > 0:
            out.wins += pnl
        else:
            out.losses += pnl
        if payments is not None:
            out.income += trade.shares * sum(amount for d, amount in payments[trade.code].items()
                                              if r.fill_date < d <= r.exit_date)
    target = costs.net_account(account, ai=ai).last - account.start_yen
    if not math.isclose(out.net, target, abs_tol=1e-6, rel_tol=1e-12):
        raise ValueError("個別損益と口座残高の変化が一致しません")
    return out
