"""固定済みの決算から財務情報と会社の通期営業利益予想を別々に取り出す。"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from light_changes import received_rows
from light_results import STATEMENT, check_period, document, last, percent, release, yen


def ratio(text):
    if text in ("", None):
        return None
    if not isinstance(text, str) or not re.fullmatch(r"-?[0-9]{1,10}(?:\.[0-9]{1,15})?", text):
        raise ValueError("比率の形式が不正です")
    return percent(Decimal(text), 1)


def basis(row):
    match = STATEMENT.fullmatch(row["DocType"])
    if not match:
        raise ValueError("会計基準を確認できません")
    return match[2], match[3]


def latest_roe(rows, current):
    annual = [r for r in rows if r["DocType"].startswith("FYFinancialStatements")]
    if not annual:
        return dict(status="no_annual")
    end = max(r["CurPerEn"] for r in annual)
    row = last([r for r in annual if r["CurPerEn"] == end])
    if row is None:
        return dict(status="ambiguous")
    check_period(row)
    if basis(row) != basis(current):
        return dict(status="basis_changed")
    value = ratio(row.get("ROE"))
    span = (date.fromisoformat(end) - date.fromisoformat(row["CurFYSt"])).days + 1
    return dict(status="reported" if value is not None else "missing", pct=value,
                start=row["CurFYSt"], end=end, days=span, source=document(row))


def fiscal(row):
    annual = row["DocType"].startswith("FYFinancialStatements")
    prefix = "NxtFY" if annual else "CurFY"
    start, end = row.get(prefix + "St"), row.get(prefix + "En")
    if (not start or not end or date.fromisoformat(start).isoformat() != start
            or date.fromisoformat(end).isoformat() != end or start > end
            or (annual and start <= row["CurFYEn"])):
        raise ValueError("会社予想の対象年度が不明です")
    return start, end


def forecast_source(row, scope):
    if row["DocType"] == "EarnForecastRevision":
        # 業績予想修正は単体予想を専用欄に収録する。非連結の決算短信とは列が異なる。
        key = "FNCOP" if scope[0] == "NonConsolidated" else "FOP"
    else:
        check_period(row)
        if scope != basis(row):
            return dict(status="basis_changed")
        key = "NxFOP" if row["CurPerType"] == "FY" else "FOP"
    amount = yen(row.get(key))
    return dict(status="reported" if amount is not None else "missing",
                op=amount, source=document(row), field=key)


def outlook(rows, current):
    """直近短信の対象年度と一致する予想。欠損時に古い予想を復活させない。"""
    try:
        target = fiscal(current)
    except (ValueError, TypeError, KeyError):
        return dict(status="unknown_year")
    scope = basis(current)
    relevant = [current]
    for row in rows:
        if row["DiscNo"] == current["DiscNo"]:
            continue
        revision = row["DocType"] == "EarnForecastRevision"
        if not revision and not STATEMENT.fullmatch(row["DocType"]):
            continue
        newer = release(row) >= release(current)
        if newer and not revision:
            # 過去の短信の訂正を当期の会社予想として使わない。
            continue
        try:
            same = fiscal(row) == target
        except (TypeError, ValueError, KeyError):
            if revision and newer:
                return dict(status="unknown_year")
            continue
        if same:
            relevant.append(row)
        elif newer and revision:
            return dict(status="different_year")
    result = dict(start=target[0], end=target[1])
    latest = last(relevant)
    if latest is None:
        return dict(result, status="ambiguous")
    result.update(forecast_source(latest, scope))
    earlier = [r for r in relevant if release(r) < release(latest)]
    if result["status"] != "reported" or not earlier:
        return result
    prior = last(earlier)
    if not prior:
        return dict(result, prior_status="ambiguous")
    try:
        previous = forecast_source(prior, scope)
    except (KeyError, TypeError, ValueError):
        return dict(result, prior_status="invalid")
    if previous["status"] != "reported":
        return dict(result, prior_status=previous["status"])
    return dict(result, prior_status="reported", previous=previous, delta=result["op"] - previous["op"])


def facts(rows, entry):
    now = entry["current"]
    if not rows or {r["Code"] for r in rows} != {entry["code"]}:
        raise ValueError("財務資料の銘柄が一致しません")
    matches = [r for r in rows if r["DiscNo"] == now["DiscNo"]]
    if len(matches) != 1 or document(matches[0]) != document(now):
        raise ValueError("参照した決算短信が一致しません")
    row = matches[0]
    result = {}
    for key, read in (("equity_ratio", lambda: ratio(row.get("EqAR"))),
                      ("cash_flow", lambda: yen(row.get("CFO"))),
                      ("roe", lambda: latest_roe(rows, row)),
                      ("outlook", lambda: outlook(rows, row))):
        try:
            value = read()
            if key in ("cash_flow", "equity_ratio"):
                value = dict(status="reported" if value is not None else "missing", value=value)
        except (ValueError, TypeError, KeyError, OverflowError):
            value = dict(status="invalid")
        result[key] = value
    return result


def details(root, record, entry):
    if entry["status"] != "linked":
        return None
    rows = received_rows(root, record["date"], record, entry)
    return facts(rows, entry)
