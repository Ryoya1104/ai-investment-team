"""照合済みの日足を使う検証専用の仮想口座。取引APIは使用しない。"""
from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
import math

from earnings_study import read
from swing.forward import JST, digest
from swing.indicators import locked_limit
from swing.paper import simulate_ifd
from swing.record_store import save_once
from team_forward import stamp
from team_exchange import SKIP

LEGACY = dict(version=1, capital=300000, slots=1, shares=100, risk_pct=2,
             earnings_days=3, days=5, fee_bps=5, entry="next_day_limit", path="low_first",
             research_only=True, trade=False, calls=11, model="gpt-6.2-sol")
RULES = dict(LEGACY, version=2, calls=3)


def moment(day, hour, minute=0):
    return datetime.combine(date.fromisoformat(day), time(hour, minute), JST)


def cost(price):
    gross = Decimal(str(price)) * RULES["shares"]
    fee = gross * RULES["fee_bps"] / 10000
    return float(gross), float(fee)


def balance(cash, event="初日", active=None, value=0, **extra):
    return dict(cash=round(cash, 5), equity=round(cash+value, 5), event=event, active=active, **extra)


def settle(prior, day, series):
    """前日までの固定済みの仮注文か保有を、当日までの足で再現する。"""
    if prior is None:
        return balance(RULES["capital"])
    if prior["next"] != day:
        raise ValueError("営業日が飛んでいます")
    position = prior["order"] or prior["account"]["active"]
    if not position:
        return balance(prior["account"]["cash"], "保有なし")
    dates = [*position["dates"], day]
    bars = [b for b in series if dates[0] <= b.date <= day]
    if ([b.date for b in bars] != dates or any(b.code != position["code"] for b in bars)
            or any(b.factor != 1 for b in bars[1:]) or digest(bars_data(bars[:-1])) != position["bars"]):
        raise ValueError("保有の価格、調整係数または営業日を要確認")
    if bars[1].o <= position["stop"]:
        return balance(position["capital"], "寄り付きが損切り水準以下・新規なし")
    result = simulate_ifd(bars, 0, position["limit"], position["stop"], position["width"],
                          order=RULES["path"])
    if not result.filled:
        return balance(position["capital"], "指値未約定・失効")
    if result.reason != "open" and result.exit_date != day:
        raise ValueError("過去の決済と不一致")
    amount, fee = cost(result.fill_price)
    cash = position["capital"] - amount - fee
    if cash < 0:
        raise ValueError("仮資金が不足しています")
    details = dict(code=position["code"], name=position["name"], entered=result.fill_date,
                   buy=result.fill_price, buy_fee=fee, close=bars[-1].c)
    if result.reason == "open":
        if len(dates)-1 < RULES["days"] or locked_limit(bars[-1]):
            active = dict(position, dates=dates, bars=digest(bars_data(bars)))
            event = "保有継続" if len(dates)>2 else "模擬買い・保有"
            if len(dates)-1 >= RULES["days"]:
                event = "値幅なし・決済持ち越し"
            return balance(cash, event, active, cost(bars[-1].c)[0], **details)
        price, event = bars[-1].c, "保有期限・引けで模擬売り"
    else:
        price = result.exit_price
        event = {"stop": "逆指値で模擬売り", "gap": "寄り付きで模擬売り"}[result.reason]
    gross, exit_fee = cost(price)
    return balance(cash+gross-exit_fee, event, sell=price, sell_fee=exit_fee,
                   pnl=round(gross-exit_fee-amount-fee, 5), **details)


def bars_data(bars):
    return [[b.date, b.code, b.o, b.h, b.l, b.c, b.factor] for b in bars]


def funding_issue(account, limit, stop):
    gross, fee = cost(limit)
    loss = gross+fee-cost(stop)[0]+cost(stop)[1]
    if gross+fee > account["cash"]:
        return "手数料込みの買付額が現金残高を超過"
    if loss > account["cash"]*RULES["risk_pct"]/100:
        return "手数料込みの想定損失が現金残高の2%を超過"
    return None


def proposal(day, account, firm, close):
    screen = firm["screen"]
    if screen["status"] != "passed" or account["active"] or firm["risk"] != "追跡可":
        return None
    if firm["assessment"] != "追跡" or firm["claim"] in (None, SKIP):
        return None
    limit, stop, width = (screen[k] for k in ("limit", "stop", "width"))
    if (close.date != day or close.code != firm["code"] or not all(map(math.isfinite, (limit, stop, width)))
            or not 0 < stop < limit or width <= 0 or screen["shares"] < RULES["shares"]):
        raise ValueError("仮注文の不整合")
    if funding_issue(account, limit, stop):
        return None
    return simulated_order(day, account, firm["code"], firm["name"], screen, close)


def simulated_order(day, account, code, name, screen, close):
    if (account["active"] or close.code != code or close.date != day or screen["status"] != "passed"
            or not 0 < screen["stop"] < screen["limit"] or screen["width"] <= 0
            or screen["shares"] < RULES["shares"] or funding_issue(account, screen["limit"], screen["stop"])):
        raise ValueError("仮注文を作成できません")
    return dict(name=name, code=code, limit=screen["limit"], stop=screen["stop"], width=screen["width"],
                dates=[day], bars=digest(bars_data([close])), capital=account["cash"])


def validate_alternatives(row):
    if "alternatives" not in row:
        return
    if row["rules"] != RULES or set(row["alternatives"]) != {"rule", "single"}:
        raise ValueError("比較方式が異なります")
    for state in row["alternatives"].values():
        if state["order"] and (state["account"]["active"] or
                               stamp(row["recorded"]) >= moment(row["next"], 9)):
            raise ValueError("比較方式の保有枠または期限に違反しています")


def history(home, first):
    result = []
    for path in sorted((home/"journal").glob("*.json")):
        row = read(path)
        signature = row.pop("checksum")
        prev = result[-1] if result else None
        if (signature != digest(row) or row["rules"] not in (LEGACY, RULES) or row["date"] != path.stem
                or row["previous"] != (prev["checksum"] if prev else None)
                or row["date"] != (prev["next"] if prev else first)
                or row["next"] <= row["date"] or not 0 <= row["calls"] <= row["rules"]["calls"]
                or row["order"] and (row["account"]["active"] or
                                    stamp(row["recorded"]) >= moment(row["next"], 9))):
            raise ValueError("模擬記録に相違・欠落があります")
        if prev and "alternatives" in prev and "alternatives" not in row:
            raise ValueError("比較方式の継続記録がありません")
        validate_alternatives(row)
        result.append(dict(row, checksum=signature))
    return result


def commit(home, prior, day, tomorrow, account, at, reason, *, source=None, firms=None,
           calls=0, order=None, stopped=False, trial=None, alternatives=None):
    if (tomorrow <= day or prior and prior["next"] != day or not 0 <= calls <= RULES["calls"]
            or at < moment(day, 15, 30) or order and (account["active"] or at >= moment(tomorrow, 9))):
        raise ValueError("未確定の判定、期限または保有枠が不正です")
    row = dict(date=day, next=tomorrow, recorded=at.isoformat(), rules=RULES, account=account,
               reason=reason, source=source, trial=trial, firms=firms or {}, calls=calls, order=order,
               stopped=stopped, previous=prior["checksum"] if prior else None)
    if alternatives is not None:
        row["alternatives"] = alternatives
        validate_alternatives(row)
    row["checksum"] = digest(row)
    save_once(home/"journal", day, row, indent=2)
    return row
