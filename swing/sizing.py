"""段階6：株数の計算（損切りまでの幅と、許容する損失から）。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SizingParams:
    capital_yen: float = 300_000  # 暫定
    risk_fraction: float = 0.02  # 1回の損失は資金の約2%（暫定）
    lot: int = 100


def shares(entry_raw: float, stop_raw: float, cash_yen: float, p: SizingParams) -> int:
    """買える株数（100株単位）。0なら条件を満たせない。

    entry_raw, stop_raw は当時の実際の値段（円）。
    """
    risk_per_share = entry_raw - stop_raw
    if risk_per_share <= 0 or entry_raw <= 0:
        return 0
    max_loss = p.capital_yen * p.risk_fraction
    by_risk = int(max_loss // risk_per_share)
    by_cash = int(cash_yen // entry_raw)
    n = min(by_risk, by_cash)
    return (n // p.lot) * p.lot
