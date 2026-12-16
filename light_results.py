"""J-Quantsの財務サマリーから、会計期間をそろえて決算実績を要約する。"""
from __future__ import annotations

import calendar
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

STATEMENT = re.compile(
    r"(FY|[123]Q|OtherPeriod)FinancialStatements_(Consolidated|NonConsolidated)_"
    r"(JP|IFRS|US|JMIS|Foreign)"
)
FLAGS = {
    "MatChgSub": "重要な子会社の異動", "SigChgInC": "連結範囲の重要な変更",
    "ChgByASRev": "基準改正に伴う会計方針変更", "ChgNoASRev": "その他の会計方針変更",
    "ChgAcEst": "会計上の見積もりの変更", "RetroRst": "遡及修正",
}
AMOUNTS = ("Sales", "OP", "NP")
DATES = ("CurFYSt", "CurFYEn", "CurPerSt", "CurPerEn")


def yen(text):
    if text in ("", None):
        return None
    if not isinstance(text, str) or not re.fullmatch(r"-?[0-9]{1,21}(?:\.0+)?", text):
        raise ValueError("金額の単位または形式を確認してください")
    return int(Decimal(text))


def percent(numerator, denominator):
    if numerator is None or denominator is None or denominator <= 0:
        return None
    value = (100 * Decimal(numerator) / denominator).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    return format(value or Decimal("0.00"), "f")


def release(row):
    return row["DiscDate"], row["DiscTime"]


def document(row):
    return {k: row[k] for k in ("DiscDate", "DiscTime", "DiscNo", "DocType")}


def last(rows):
    """号数の大小は公表の前後を表さない。同時刻の複数行は選べない。"""
    latest = max(map(release, rows))
    matches = [r for r in rows if release(r) == latest]
    return matches[0] if len(matches) == 1 else None


def check_period(row):
    match = STATEMENT.fullmatch(row["DocType"])
    period = row["CurPerType"]
    if not match or (match[1] != period and not (match[1] == "OtherPeriod" and period in ("4Q", "5Q"))):
        raise ValueError("決算短信と会計期間が一致しません")
    start, end, begin, through = (row[k] for k in DATES)
    if (any(date.fromisoformat(row[k]).isoformat() != row[k] for k in DATES)
            or not start == begin <= through <= end or through > row["DiscDate"]
            or (period == "FY") != (through == end)):
        raise ValueError("決算の累計期間が不正です")


def same_last_year(current, prior, *, end):
    a, b = map(date.fromisoformat, (current, prior))
    if a.year - 1 != b.year or a.month != b.month:
        return False
    if end and (a.month, a.day) in ((2, 28), (2, 29)):
        if a.day == calendar.monthrange(a.year, a.month)[1]:
            return b.day == calendar.monthrange(b.year, b.month)[1]
    return a.day == b.day


def comparison(rows, current):
    if current.get("RetroRst") == "true":
        return "restated", None
    peers = [r for r in rows if r["CurPerType"] == current["CurPerType"]
             and all(same_last_year(current[k], r[k], end=k.endswith("En")) for k in DATES)]
    if not peers:
        return "no_period", None
    prior = last(peers)
    if prior is None:
        return "ambiguous", None
    if prior["DocType"] != current["DocType"]:
        return "basis_changed", None
    return "matched", prior


def actual(row):
    amounts = {k: yen(row.get(k)) for k in AMOUNTS}
    for key in FLAGS:
        if row.get(key) not in ("true", "false", "", None):
            raise ValueError("会計上の変更フラグが不正です")
    return dict(document(row), **{k: row[k] for k in (*DATES, "CurPerType")},
                **amounts, margin_pct=percent(amounts["OP"], amounts["Sales"]),
                flags=[k for k in FLAGS if row.get(k) == "true"])


def change(current, prior):
    if current is None or prior is None:
        return {"delta": None, "pct": None}
    return {"delta": current - prior, "pct": percent(current - prior, prior)}


def summarize(rows):
    """入力は受信・開示・銘柄を照合済みの一社の履歴。"""
    if len({r["Code"] for r in rows}) > 1:
        raise ValueError("異なる銘柄の実績を比較できません")
    statements = [r for r in rows if "FinancialStatements" in r["DocType"]]
    if not statements:
        return {"status": "no_statement"}
    # より古い会計期間の訂正が最後に配信される場合がある。欠損時も前の期へ戻さない。
    try:
        for row in statements:
            if date.fromisoformat(row["CurPerEn"]).isoformat() != row["CurPerEn"]:
                raise ValueError("会計期間が不正です")
        end = max(r["CurPerEn"] for r in statements)
        current = last([r for r in statements if r["CurPerEn"] == end])
        if current is None:
            return {"status": "ambiguous"}
        check_period(current)
        now = actual(current)
        if all(now[k] is None for k in AMOUNTS):
            return dict(status="missing_amounts", current=now)
    except (TypeError, ValueError, KeyError, OverflowError):
        return {"status": "invalid_statement"}
    prior = None
    try:
        peers = [r for r in statements if same_last_year(end, r["CurPerEn"], end=True)]
        for row in peers:
            check_period(row)
        reason, previous = comparison(peers, current)
        if previous:
            prior = actual(previous)
    except (TypeError, ValueError, KeyError, OverflowError):
        reason = "invalid_prior"
    changes = {k: change(now[k], prior[k]) for k in AMOUNTS} if prior else {}
    return dict(status="linked", current=now, comparison=reason, previous=prior, changes=changes)
