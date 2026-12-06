"""段階2：ファンダメンタルAIに渡す資料を、J-Quants の決算のまとめ（/fins/summary）から作る。

design/ai-judgment-criteria-draft.md（第3版）の4-3の表の項目（F1〜F8）と同じ並び・名前にする。
- 判断の時点までに開示された決算だけを使う（DiscDate が as_of 以前）。
- 伸び率は、同じ種類の期間（通期・第2四半期累計など）の1年前と比べる。前年が見つからない、
  または前年の値が0以下なら None（AIを呼ばずに「判断できない」と記録する）。
- J-Quants にない項目（継続企業の注記）や、四半期では出ない項目は、その旨を値に書く。
数値の書き方は materials.py と同じ（%は小数2桁、円は整数）。
"""

from __future__ import annotations

import datetime as dt

from .materials import Material

PERIOD_JA = {"FY": "通期", "1Q": "第1四半期累計", "2Q": "第2四半期累計", "3Q": "第3四半期累計"}


def _f(x) -> float | None:
    try:
        return float(x) if x not in (None, "") else None
    except ValueError:
        return None


def _is_statement(r: dict) -> bool:
    return "FinancialStatements" in r.get("DocType", "") and _f(r.get("Sales")) is not None and _f(r.get("OP")) is not None


def _year_before(d: str) -> str:
    y, m, day = map(int, d.split("-"))
    try:
        return dt.date(y - 1, m, day).isoformat()
    except ValueError:  # 2月29日
        return dt.date(y - 1, m, 28).isoformat()


def _pct(x: float) -> str:
    return f"{x * 100:.2f}"


def fundamental_materials(rows: list[dict], close: float, as_of: str) -> list[Material] | None:
    """rows は1銘柄の /fins/summary の行。close は判断の時点の終値（当時の実際の値段）。"""
    seen = sorted((r for r in rows if r.get("DiscDate", "") <= as_of and _is_statement(r)),
                  key=lambda r: (r["DiscDate"], r.get("DiscTime", "")))
    if not seen:
        return None
    cur = seen[-1]
    prev = [r for r in seen if r.get("CurPerType") == cur.get("CurPerType")
            and r.get("CurPerEn") == _year_before(cur["CurPerEn"]) and r.get("DocType") == cur.get("DocType")]
    if not prev:
        prev = [r for r in seen if r.get("CurPerType") == cur.get("CurPerType")
                and r.get("CurPerEn") == _year_before(cur["CurPerEn"])]
    if not prev:
        return None
    p = prev[-1]
    s0, s1, o0, o1 = _f(p["Sales"]), _f(cur["Sales"]), _f(p["OP"]), _f(cur["OP"])
    if s0 <= 0 or o0 <= 0:
        return None
    fy = [r for r in seen if r.get("CurPerType") == "FY"]
    last_fy = fy[-1] if fy else None
    eps = _f(last_fy.get("EPS")) if last_fy else None
    bps = _f(last_fy.get("BPS")) if last_fy else None
    np_, eq = (_f(last_fy.get("NP")), _f(last_fy.get("Eq"))) if last_fy else (None, None)
    eqar = _f(cur.get("EqAR"))
    cfo = _f(cur.get("CFO"))
    basis = "単体" if "NonConsolidated" in cur.get("DocType", "") else "連結"
    na = "計算できない"
    return [
        Material("F1", "sales_growth_pct", _pct(s1 / s0 - 1)),
        Material("F1", "op_growth_pct", _pct(o1 / o0 - 1)),
        Material("F1", "period_end", cur["CurPerEn"]),
        Material("F1", "period_type", PERIOD_JA.get(cur.get("CurPerType", ""), cur.get("CurPerType", ""))),
        Material("F1", "basis", basis),
        Material("F2", "op_margin_pct", _pct(o1 / _f(cur["Sales"])) if _f(cur["Sales"]) else na),
        Material("F3", "roe_pct", _pct(np_ / eq) if np_ is not None and eq else na),
        Material("F4", "equity_ratio_pct", _pct(eqar) if eqar is not None else na),
        Material("F5", "cfo_yen", f"{cfo:.0f}" if cfo is not None else "この期の開示なし（四半期）"),
        Material("F6", "going_concern_note", "未確認（J-Quantsにない）"),
        Material("F7", "per_actual", f"{close / eps:.2f}" if eps and eps > 0 else na),
        Material("F7", "pbr", f"{close / bps:.2f}" if bps and bps > 0 else na),
        Material("F8", "filed_at", f"{cur['DiscDate']} {cur.get('DiscTime', '')[:5]}".strip()),
    ]
