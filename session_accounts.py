"""全営業日に3口座を独立して繰り越す。日足がない保有を勝手に決済しない。"""
import argparse
from collections import Counter
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

import light_day
import paper_book as book
import paper_trio as trio
import session_judge
from session_prices import checked, lock
from swing.bars import Bar
from swing.forward import digest
from team_inputs import private_folder
from team_priority_exits import sell


def replay(work, pool):
    answers, logs = {}, []
    for number, group in enumerate(session_judge.batches(pool)):
        result, used = session_judge.one(work, group, pool["calendar"][-1], number, False)
        if used or answers.keys() & result["rows"].keys():
            raise ValueError("再生中の新規回答・重複回答")
        answers.update(result["rows"])
        logs.extend(result["logs"])
    if answers.keys() != pool["cases"].keys():
        raise ValueError("審査結果の欠落")
    return answers, logs


def verify_sale(position, bars, account):
    sell_day = sell(bars, Decimal(str(account["buy"])), Decimal(str(position["stop"])),
                    Decimal(str(position["width"])), bars[1].o>position["limit"], book.RULES["path"], "trigger",
                    carry_locked=True)
    if (sell_day["state"] != "filled" or sell_day["last"] != bars[-1].date or
            abs(float(sell_day["price"])-account["sell"]) > 1e-6):
        raise ValueError("売却日と価格の検算に差があります")


def audit_cash(states):
    # 決済時の入出金を売買イベントから独立に積み上げ、日ごとの残高と照合。
    cash = Decimal(book.RULES["capital"])
    rate = Decimal(book.RULES["fee_bps"])/10000
    size = book.RULES["shares"]
    held = None
    for state in states:
        d, account = state["date"], state["account"]
        if account.get("entered") == d:
            if held:
                raise ValueError("保有枠超過")
            held = account["code"]
            cash -= Decimal(str(account["buy"]))*size*(1+rate)
        if "sell" in account:
            if held!=account["code"]:
                raise ValueError("保有前の売却")
            cash += Decimal(str(account["sell"]))*size*(1-rate)
            held = None
        equity = cash+(Decimal(str(account["close"]))*size if held else 0)
        if (abs(float(cash)-account["cash"])>0.001 or abs(float(equity)-account["equity"])>0.001
                or held != (account["active"] or {}).get("code") or held and state["order"]):
            raise ValueError("口座の現金・評価額・保有記録を確認してください")


def simulate(arm, pool, prices, answers, *, strict_fill=False):
    calendar, periods = pool["calendar"], pool["periods"]
    if not calendar or calendar!=sorted(set(calendar)) or calendar!=list(periods) or calendar!=list(prices):
        raise ValueError("日付の順序・対応を確認してください")
    states, previous, series = [], None, []
    for i,d in enumerate(calendar):
        position = (previous["order"] or previous["account"]["active"]) if previous else None
        market = {}
        if position:
            code = position["code"]
            if code not in prices[d]:
                raise ValueError(f"{d} {code} 保有または注文中に日足なし")
            if previous["order"]:
                series = [Bar(**prices[previous["date"]][code])]
            series.append(Bar(**prices[d][code]))
            market[code] = series
        if (strict_fill and position and previous["order"] and series[-1].o>position["limit"]
                and series[-1].l==position["limit"] and series[-1].factor==1):
            account = book.balance(position["capital"], "指値に接触のみ・失効")
        else:
            account = trio.advance(previous,d,market)
        if "sell" in account:
            verify_sale(position,series,account)
        firms = {f["label"]:f for f in periods[d]}
        if len(firms)!=len(periods[d]) or any(f["published"]>=d for f in firms.values()):
            raise ValueError("分析会社の重複または未来の予定")
        for f in firms.values():
            market[f["code"]] = [Bar(**prices[d][f["code"]])]
        rows = {} if arm=="rule" else {k:answers[f["evidence"]] for k,f in firms.items()}
        entry = trio.allocate(arm,account,d,firms,rows,market)
        previous = dict(entry,date=d,next=calendar[i+1] if i+1<len(calendar) else None)
        states.append(previous)
    audit_cash(states)
    return states

def report(states):
    metrics = trio.metrics(states)
    daily, months, orders = [], {}, []
    total = 0
    for state in states:
        d, a = state["date"],state["account"]
        m = months.setdefault(d[:7],dict(equity=0, trades=0, wins=0))
        m["equity"] = a["equity"]
        if "pnl" in a:
            m["trades"] += 1
            m["wins"] += int(a["pnl"]>0)
        if a.get("entered")==d:
            orders[-1].update(fill=d,buy=a["buy"],state="保有中")
            total += a["buy_fee"]
        if "sell" in a:
            orders[-1].update(sold=d,sell=a["sell"],state=a["event"],pnl=a["pnl"])
            total += a["sell_fee"]
        if orders and orders[-1].get("due")==d and "fill" not in orders[-1]:
            orders[-1].update(state=a["event"])
        order = state["order"]
        if order:
            orders.append(dict(signal=d, due=state["next"], name=order["name"],code=order["code"],
                               limit=order["limit"],stop=order["stop"],state="次営業日待ち"))
        daily.append(dict(day=d,equity=a["equity"],cash=a["cash"],pnl=a.get("pnl"),held=a.get("name") if a["active"] else None,
                          event=a["event"],name=a.get("name"),next=order["name"] if order else None,reason=state["reason"]))
    last = book.RULES["capital"]
    for month in months.values():
        month["change"] = round(month["equity"]-last,5)
        last = month["equity"]
    realized = round(sum(t.get("pnl",0) for t in orders),5)
    unrealized = round(metrics["net"]-realized,5)
    if (len(orders)!=metrics["submitted"] or metrics["trades"]!=sum("sold" in o for o in orders) or
            not states[-1]["account"]["active"] and abs(unrealized)>0.001):
        raise ValueError("決済数・損益の不一致")
    return dict(metrics,days=daily,months=months,orders=orders,realized=realized,unrealized=unrealized,
                fees=round(total,5),unfilled=sum("fill" not in x and x["due"] is not None for x in orders),
                active=bool(states[-1]["account"]["active"]),ending=last)


@contextmanager
def assumptions(**values):
    original = book.RULES.copy()
    try:
        book.RULES.update(values)
        yield
    finally:
        book.RULES.update(original)


def run(work):
    pool = checked(work/"pool.json")
    prices = checked(work/"prices.json")
    if digest(prices)!=pool["prices"]:
        raise ValueError("審査時の価格に相違があります")
    answers, logs = replay(work,pool)
    results = {}
    for arm in trio.ARMS:
        baseline = report(simulate(arm,pool,prices["prices"],answers))
        sensitivity = {"strict_fill":trio.metrics(simulate(arm,pool,prices["prices"],answers,strict_fill=True))}
        for k, params in (("higher_cost",dict(fee_bps=10)),("high_first",dict(path="high_first"))):
            with assumptions(**params):
                sensitivity[k] = trio.metrics(simulate(arm,pool,prices["prices"],answers))
        results[arm] = dict(baseline, sensitivity=sensitivity)
        print(arm, {k:v for k,v in results[arm].items() if k not in ("days","months","orders")})
    calendar=pool["calendar"]
    etf=light_day.BENCHMARK_CODE
    market=prices["prices"]
    benchmark = [Bar(**market[d][etf]) for d in calendar]
    from swing.bars import readjust
    adjusted=readjust(benchmark)
    relative=round((adjusted[-1].ac/adjusted[1].ao-1)*100,3)
    data = dict(first=calendar[0],last=calendar[-1],sessions=len(calendar),price_count=sum(pool["reasons"].values()),
                screened=pool["reasons"]["passed"],selected=sum(map(len,pool["periods"].values())),
                unique=len(answers),empty=sum(not v for v in pool["periods"].values()),model=book.RULES["model"],
                rules=book.RULES, calls=len(logs),tokens=sum(r["input_tokens"]+r["output_tokens"] for r in logs),
                pool=digest(pool), proof=digest([logs,answers]),benchmark=relative, results=results)
    lock(work/"all-sessions.json",data)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    run(private_folder(args.out))
