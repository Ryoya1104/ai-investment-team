"""対象にする銘柄（東証の株式）の判定。ETF・REITなどを外す。

J-Quantsの上場銘柄一覧の市場区分（MktNm）が、プライム・スタンダード・グロースの銘柄だけを株式とみなす。
ETF・REITは市場区分が「その他」で、この3つに入らないことを実データで確かめた（2026年12月1日）。
"""

from __future__ import annotations

STOCK_MARKETS = ("プライム", "スタンダード", "グロース")


def stock_codes(master_rows: list[dict]) -> set[str]:
    return {str(r.get("Code")) for r in master_rows if str(r.get("MktNm", "")) in STOCK_MARKETS}
