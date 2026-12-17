"""本人の確認用に最大1社を表示。証券会社への送信機能は持たない。"""
from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal

import light_day
import light_study
from earnings_study import read
from light_roster import read_snapshot
from paper_book import RULES, moment
from swing.order_slip import round_up
from swing.forward import JST, digest
from team_forward import sessions, stamp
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


def coverage_ok(total, continuous):
    # 分母には連続しなかった会社も含める。表示用の丸め値で判定しない。
    if not 0 <= continuous <= total:
        raise ValueError("連続銘柄数が不正です")
    return total > 0 and continuous*10 >= total*9


def shortlist(row, manual, clean):
    """3役が当時審査した会社に限り、順位順で照合用の1社を探す。"""
    counts = dict(lead=0, liquid=0, budget=0, risk=0)
    pnl = Decimal(str(manual["realized"]))
    selected = [item for item in row["selection"]["items"] if "label" in item]
    if (not 1 <= len(selected) <= 5 or len(selected) != len(row["firms"])
            or len({i["code"] for i in selected}) != len(selected)
            or {i["label"] for i in selected} != row["firms"].keys()
            or row["review"]["rows"].keys() != row["firms"].keys()):
        raise ValueError("審査対象が一致しません")
    first = None
    for rank, item in enumerate(selected, 1):
        key = item["label"]
        firm = row["firms"][key]
        votes = row["review"]["rows"][key]
        if (item["rank"] != rank or item.get("reason") or item["code"] != firm["code"]
                or item["name"] != firm["name"]):
            raise ValueError("選考順位か会社が一致しません")
        if votes["統括"]["評価"] != "候補":
            continue
        if votes["反証"]["評価"] not in ("懸念", "該当なし"):
            raise ValueError("反証と判定が不整合です")
        counts["lead"] += 1
        if firm["code"] not in clean:
            continue
        counts["liquid"] += 1
        check = firm["screen"]
        price, stop, width = (Decimal(str(check[k])) for k in ("limit", "stop", "width"))
        if (check["status"] != "passed" or not 0 < stop < price or not 0 < width
                or not all(v.is_finite() for v in (price, stop, width))
                or (date.fromisoformat(firm["schedule"])-date.fromisoformat(row["date"])).days <= 3):
            raise ValueError("価格条件・決算予定が不正です")
        gross = price*manual["shares"]
        if gross > manual["cap"] + min(0, pnl):
            continue
        counts["budget"] += 1
        loss = (price-stop)*manual["shares"]
        if loss <= manual["one"] and pnl-loss >= -manual["total"]:
            counts["risk"] += 1
            if not first:
                first = dict(rank=rank, code=firm["code"][:4], name=firm["name"],
                             limit=float(price), stop=float(stop), width=float(width),
                             gross=float(gross), loss=float(loss), schedule=firm["schedule"])
    return dict(counts=counts, candidate=first, state="fees" if first else "skip")


def review(home, row, manual, at):
    """10万円の本人照合専用。模擬注文の有無や模擬口座の保有を本人の状態と混同しない。"""
    if not row:
        return dict(state="waiting")
    try:
        day, target = row["date"], row["next"]
        if date.fromisoformat(day) >= date.fromisoformat(target):
            raise ValueError("対象日が不正です")
        market, clean = inspect_market(home.parent/"jquants-light", day)
        if bool(market["short"]) != row["stopped"] or row.get("mismatch") or row.get("selection_error"):
            raise ValueError("確定記録が一致しません")
        market["qualified"] = coverage_ok(market["liquid"], market["continuous"])
        result = dict(market=market, target=target)
        if manual["blocked"] or manual.get("last") == at.astimezone(JST).date().isoformat():
            return dict(result, state="account")
        if at >= moment(target, 9):
            return dict(result, state="expired")
        if not market["qualified"]:
            return dict(result, state="stopped")
        if not row.get("selection") or row["selection"]["comparison"] or row["cap"] != 3:
            return dict(result, state="reference")
        if not row.get("review") or row["calls"] != 3:
            return dict(result, state="unreviewed" if row["firms"] else "skip")
        # 旧方式・比較用の再集計・締切後の回答は流用しない。
        calendar = read(home/"calendar"/(day+".json"))
        if calendar.pop("checksum") != digest(calendar) or calendar["date"] != day:
            raise ValueError("営業日表が一致しません")
        trading = sessions(day, calendar["sessions"])
        if (trading[0] != target
                or not moment(day, 20, 15) <= stamp(row["review"]["cutoff"]) <= stamp(row["recorded"]) <= at):
            raise ValueError("営業日・判定時刻が不正です")
        summary = shortlist(row, manual, clean)
        card = summary["candidate"]
        if card:
            # 既存の試算と同じ開始価格。約定値連動の値幅指定には読み替えない。
            stop, width = (Decimal(str(card[k])) for k in ("stop", "width"))
            start = round_up(float(stop+width))
            if Decimal(str(start)) != stop+width:
                raise ValueError("追従開始価格の刻みを確認してください")
            # 第5営業日は模擬運用の比較日。楽天の期限をここから自動決定しない。
            card.update(trailStart=start, paperEnd=trading[RULES["days"]-1])
        return dict(result, **summary)
    except (ArithmeticError, ValueError, OSError, TypeError, LookupError, AttributeError):
        return dict(state="error")
