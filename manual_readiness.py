"""本人用の日次照合。検証済みの集計だけを表示し、売買指示を作らない。"""
from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal

import light_day
import light_study
from light_roster import read_snapshot
from swing.universe import stock_codes

MIN_VALUE = 100_000_000


def inspect_market(root, day):
    audit, coverage, seal = light_study.inputs(root, day)
    light_study.read_saved(root, day, seal)
    days = sorted(p.stem for p in (root/"bars").glob("*.json") if audit["start"] <= p.stem <= day)
    if (len(days) != light_day.HISTORY or days[0] != audit["start"] or days[-1] != day
            or not coverage["gaps"].keys() <= set(days)):
        raise ValueError("監査対象日が一致しません")
    master, master_hash = read_snapshot(root/"master"/(day+".json"), day)
    light_day.index_rows(master["rows"], day)
    stocks = stock_codes(master["rows"])
    prices, latest_hash = read_snapshot(root/"bars"/(day+".json"), day)
    series = hashlib.sha256(latest_hash)
    rosters = hashlib.sha256(master_hash)
    for d in reversed(days[:-1]):
        listing = root/"master"/(d+".json")
        if not listing.exists():
            listing = root/"roster"/listing.name
        rosters.update(hashlib.sha256(listing.read_bytes()).digest())
        series.update(hashlib.sha256((root/"bars"/(d+".json")).read_bytes()).digest())
    if (master_hash.hex() != coverage["master_sha256"] or series.hexdigest() != coverage["prices_sha256"]
            or rosters.hexdigest() != audit["roster_sha256"]):
        raise ValueError("照合後に上場一覧か価格が変更されました")
    index = light_day.index_rows(prices["rows"], day)
    empty, absent = set(audit["no_trade"]), set(audit["outside_roster"])
    excluded = empty | absent
    expected, usable = audit["expected"], audit["usable"]
    if (not stocks or len(stocks)+1 != expected or not stocks <= index.keys()
            or light_day.BENCHMARK_CODE in stocks or not excluded <= stocks
            or len(excluded) != audit["excluded"] or len(empty & absent) != audit["overlap"]):
        raise ValueError("母集団か除外理由が不一致です")
    liquid = set()
    for code in stocks:
        bar = light_day.checked_bar(index[code])
        if bar is None:
            if code not in empty:
                raise ValueError("売買なしの記録が不一致です")
        elif bar.value >= MIN_VALUE:
            liquid.add(code)
    clean = liquid - excluded
    required = (9*expected+9)//10
    return dict(date=day, sessions=audit["sessions"], expected=expected, usable=usable,
                short=max(0, required-usable), empty=len(empty-absent), absent=len(absent-empty),
                both=len(empty & absent), liquid=len(liquid), continuous=len(clean)), clean


def review(home, row, manual):
    """直近の確定日だけを対象にする。手数料と実際の余力は未入力なので費用前の除外のみ。"""
    if not row:
        return dict(state="waiting")
    try:
        day, next_day = row["date"], row["next"]
        if date.fromisoformat(day) >= date.fromisoformat(next_day):
            raise ValueError("対象日が不正です")
        market, clean = inspect_market(home.parent/"jquants-light", day)
        if bool(market["short"]) != row["stopped"] or row.get("mismatch") or row.get("selection_error"):
            raise ValueError("確定記録が一致しません")
        result = dict(market=market, target=next_day)
        if manual.get("blocked"):
            return dict(result, state="account")
        if row["stopped"]:
            return dict(result, state="stopped")
        if not row["order"]:
            return dict(result, state="skip")
        if not row.get("review") or not row.get("selection") or row["selection"]["comparison"]:
            return dict(result, state="reference")
        # 3役の確定資料から件数だけを再集計。模擬注文の株数・金額は引き継がない。
        counts = dict(lead=0, liquid=0, budget=0, risk=0)
        pnl = Decimal(str(manual["realized"]))
        for key, firm in row["firms"].items():
            if row["review"]["rows"][key]["統括"]["評価"] != "候補":
                continue
            counts["lead"] += 1
            if firm["code"] not in clean:
                continue
            counts["liquid"] += 1
            check = firm["screen"]
            price, stop = (Decimal(str(check[k])) for k in ("limit", "stop"))
            if check["status"] != "passed" or not 0 < stop < price:
                raise ValueError("価格条件が不正です")
            if price*manual["shares"] > manual["cap"] + min(0, pnl):
                continue
            counts["budget"] += 1
            loss = (price-stop)*manual["shares"]
            if loss <= manual["one"] and pnl-loss >= -manual["total"]:
                counts["risk"] += 1
        return dict(result, state="estimate", counts=counts)
    except (ArithmeticError, ValueError, OSError, TypeError, LookupError, AttributeError):
        return dict(state="error")
