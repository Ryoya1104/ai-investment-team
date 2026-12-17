"""候補日の仮の資金検査で、1単元の金額と初期損失幅を別々に確認する。"""
from __future__ import annotations

from datetime import date, datetime
from html import escape as esc
import math

import light_study
from swing.bars import readjust
from swing.forward import JST, digest
from swing.lead import LeadParams, exit_values
from swing.order_slip import round_down, round_up, tick
from swing.sizing import SizingParams
import team_history
from team_review import Budget, screen

LABELS = dict(passed="金額と想定損失は仮条件内", cash="1単元の金額が仮資金を超過",
              risk="1単元の想定損失が仮上限を超過", both="1単元で金額と想定損失が仮条件を超過",
              rounding="値段の刻みで損切り位置や幅を設定できず")


def assess(code, day, series, reviewed, scheduled, expected, budget):
    params = LeadParams()
    order = [b.date for b in series]
    if (not series or order != sorted(set(order)) or order[-1] != day or reviewed.isoformat() < day
            or any(b.code != code for b in series)):
        raise ValueError("仮の資金確認に必要な会社と日付が異なります")
    bars = readjust(series)
    if screen(bars, reviewed, scheduled, budget) != expected:
        raise ValueError("候補日時点の仮条件を復元できません")
    status = expected["status"]
    if status not in {"outside_budget", "passed"}:
        return None
    low = min(b.al for b in bars[-params.stop_low_days:])
    raw, width = exit_values(bars, len(bars)-1, params)
    close = bars[-1].c
    limit, stop = round_down(close), round_up(raw)
    size = SizingParams(capital_yen=budget.capital, risk_fraction=budget.risk_pct/100)
    unit, cap = size.lot, size.capital_yen*size.risk_fraction
    cost, loss = unit*limit, unit*(limit-stop)
    if stop >= limit or stop <= 0 or math.floor(width/tick(limit)+1e-9) <= 0:
        reason, loss = "rounding", None
    else:
        funding, excess = cost > budget.capital, loss > cap
        reason = "both" if funding and excess else "cash" if funding else "risk" if excess else "passed"
    if (status == "passed") != (reason == "passed"):
        raise ValueError("仮の資金確認と1単元の検算が一致しません")
    if status == "passed" and (stop != expected["stop"] or limit != expected["limit"] or expected["shares"] < unit):
        raise ValueError("仮条件の損切りまたは価格が異なります")
    evidence = dict(code=code, day=day, reason=reason, unit=unit, capital=budget.capital, rate=budget.risk_pct,
                    cap=cap, close=close, limit=limit, stop=stop, low=low, days=params.stop_low_days,
                    below=params.stop_below, cost=cost, loss=loss, screen=digest(expected))
    return dict(evidence, checksum=digest(evidence))


def verify(item, code, day, expected):
    if expected["status"] not in {"passed", "outside_budget"}:
        if item is not None:
            raise ValueError("価格の確認前に除外された会社です")
        return
    if (not item or item["code"] != code or item["day"] != day or item["screen"] != digest(expected)
            or item["reason"] not in LABELS or (item["reason"] == "passed") != (expected["status"] == "passed")
            or item.get("checksum") != digest({k: v for k, v in item.items() if k != "checksum"})):
        raise ValueError("会社、時点または仮資金の計算が一致しません")


def live(root, source, schedules):
    rows, day = source["report"]["rows"], source["date"]
    budget = Budget(**source["budget"])
    at = datetime.fromisoformat(source["report"]["cutoff"])
    if not at.tzinfo or set(rows) != set(schedules):
        raise ValueError("仮条件の照合時点と決算予定が必要です")
    audit, coverage, sha = light_study.inputs(root, day)
    study = light_study.read_saved(root, day, sha)
    if set(study["labels"]) != set(rows):
        raise ValueError("仮条件を確認する銘柄に不一致があります")
    market, _ = light_study.market(root, day, audit, coverage)
    result = {}
    for label, item in schedules.items():
        code = study["labels"][label]
        row = rows[label]
        if (item["schedule"] != row["schedule"] or item["at"] != at.isoformat()
                or item["code"] != code or item["day"] != day):
            raise ValueError("当時の銘柄、日付、予定が異なります")
        scheduled = date.fromisoformat(row["schedule"]) if item["status"] == "known" else None
        result[label] = assess(code, day, market[code], at.astimezone(JST).date(), scheduled,
                               row["research"]["screen"], budget)
    return result


def monthly(verified, original, market):
    if set(verified["daily"]) != set(original["packets"]):
        raise ValueError("候補日が異なります")
    sessions = original["calendar"]
    result = {}
    for day, checks in verified["daily"].items():
        stop = sessions.index(day)+1
        dates = sessions[max(0, stop-team_history.WINDOW):stop]
        rows = original["packets"][day]["rows"]
        if len(dates) != team_history.WINDOW or set(checks) != set(rows):
            raise ValueError("当初の候補または日足が不足しています")
        for label, item in checks.items():
            code = item["code"]
            if code != rows[label]["code"] or any(code not in market.get(d, {}) for d in dates):
                raise ValueError("仮の検査と会社または価格が異なります")
            next_day = item["calendar"]["next"]
            scheduled = date.fromisoformat(next_day["SchDate"]) if next_day else None
            result[day, label] = assess(code, day, [market[d][code] for d in dates], date.fromisoformat(day),
                                        scheduled, item["screen"], team_history.BUDGET)
    return result


def yen(value):
    return f"{value:,.2f}".rstrip("0").rstrip(".")+"円"


def render(item):
    if not item:
        return ""
    first = (f'<p class="funds"><b>{item["unit"]}株での確認</b>　{esc(LABELS[item["reason"]])}。'
             f'仮の金額 {yen(item["cost"])} ／ 仮資金 {yen(item["capital"])}。')
    if item["loss"] is None:
        return first+"想定損失は計算できません。</p>"
    return f"""{first}
    想定損失 {yen(item["loss"])} ／ 仮上限 {yen(item["cap"])}（仮資金の{item["rate"]:g}%）。
    <small>候補日の終値を基にした価格 {yen(item["limit"])} と、直近{item["days"]}日の安値 {yen(item["low"])} から
    {item["below"]*100:g}%下を値段の刻みに合わせた仮の損切り位置 {yen(item["stop"])} の差で試算。
    1単元だけの比較です。寄り付きの値飛びや費用によって実際の損失は大きくなる可能性があります。発注はしません。</small></p>"""
