"""固定した判定資料で数量と損失枠を比較する。模擬・実運用の設定には触れない。"""
import argparse
from collections import Counter
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR
from functools import lru_cache
from pathlib import Path

import session_entry as entry
from session_prices import checked, lock
from swing.bars import Bar
from swing.forward import digest
from swing.indicators import locked_limit
from swing.paper import simulate_ifd
from team_inputs import private_folder

CAPITAL = D(100000)
LOTS = (100, 200, 300, "lots")
ODD = (10, 25, 33, 50, 75, "odd")
BUDGETS = (500, 1000, 1500, 2000, 2500, 3000, "2%")
BRACKETS = ((50000,55), (100000,99), (200000,115), (500000,275),
            (1000000,535), (1500000,640), (30000000,1013))


@lru_cache(maxsize=32768)
def fee(price, n, mode, buying):
    gross = price*n
    if mode == "tier":
        return D(next((cost for ceiling,cost in BRACKETS if gross <= ceiling), 1070))
    if mode == "spread":
        # 単元未満の場合の費用感度のみ。実際の気配・指値・約定を再現しない。
        ref = price*(D("1.0022") if buying else D("0.9978"))
        unit = ref.to_integral_value(rounding=ROUND_CEILING if buying else ROUND_FLOOR)
        return abs(unit-price)*n
    return gross*D({"zero":"0","normal":"0.0005","double":"0.001"}[mode])


def plan(candidates, cash, size, budget, mode):
    allowed = cash*D("0.02") if budget == "2%" else D(budget)
    available = min(cash,CAPITAL)
    for gate in candidates:
        limit, stop = gate["limit"], gate["stop"]
        if size == "lots":
            choices = range(min(int(available//limit),gate["ceiling"])//100*100,0,-100)
        elif size == "odd":
            choices = range(min(99,int(available//limit)),0,-1)
        else:
            choices = (size,)
        for n in choices:
            if n > gate["ceiling"]:
                continue
            spend = n*limit+fee(limit,n,mode,True)
            if spend > available:
                continue
            risk = spend-n*stop+fee(stop,n,mode,False)
            if risk <= allowed:
                return dict(gate, n=n, planned=risk, bound=allowed, spend=spend)
    return None


def candidates(inputs):
    days, periods, features, quotes, answers = inputs
    pool = {}
    for day in days:
        rows = pool[day] = []
        for firm in periods[day]:
            code, gate = firm["code"],firm["screen"]
            value = quotes[day][code]["value"] >= 100_000_000
            if (not firm["published"] < day < firm["scheduled"] or gate["status"] != "passed"
                    or value != features[day][code]["checks"]["value"] or not 0 < gate["stop"] < gate["limit"]
                    or gate["width"] <= 0 or gate["shares"] < 100):
                raise ValueError("判定時点または候補条件の不一致")
            if value and answers[firm["evidence"]]["統括"]["評価"] == "候補":
                rows.append(dict(code=code, name=firm["name"], signal=day, ceiling=gate["shares"],
                                 limit=D(str(gate["limit"])), stop=D(str(gate["stop"])), width=gate["width"]))
    return pool,quotes


def num(x):
    return float(round(x,6))


def replay(inputs, size, budget, mode="normal", *, high=False, strict=False, halt=False, detail=False):
    pool,quotes = inputs
    cash = peak = equity = CAPITAL
    worst = paid = D(0)
    active = None
    orders, months, daily = [], {}, []
    halted = None
    for day, choices in pool.items():
        equity = cash
        if active is not None:
            o = active
            code, n = o["code"],o["n"]
            bar = Bar(**quotes[day][code])
            if bar.factor != 1 or bar.code != code or bar.date != day:
                raise ValueError("価格履歴・調整日の確認が必要です")
            bars.append(bar)
            limit = float(o["limit"])
            initial = len(bars) == 2
            result = simulate_ifd(bars,0,limit,float(o["stop"]),o["width"],
                                  order="high_first" if high else "low_first")
            if initial and (not result.filled or bar.o <= o["stop"]
                            or strict and bar.o > limit == bar.l):
                o["state"] = "不成立"
                active = None
            else:
                if not result.filled or result.exit_date != day:
                    raise ValueError("過去の約定と不一致")
                if initial:
                    buy = D(str(result.fill_price))
                    charge = fee(buy,n,mode,True)
                    cost = buy*n+charge
                    if cost > o["spend"] or cost > cash:
                        raise ValueError("買付余力超過")
                    o.update(fill=day, buy=buy, cost=cost, state="保有")
                    cash -= cost
                    paid += charge
                if result.reason == "open" and (len(bars)<=5 or locked_limit(bar)):
                    equity = cash+D(str(bar.c))*n
                else:
                    sale = D(str(bar.c if result.reason=="open" else result.exit_price))
                    charge = fee(sale,n,mode,False)
                    net = sale*n-charge
                    o.update(sold=day,sell=sale,pnl=net-o["cost"],state="決済")
                    cash += net
                    paid += charge
                    equity = cash
                    active = None
                    if halt and cash <= CAPITAL-5000:
                        halted = day
        if active is None and not halted:
            active = plan(choices,cash,size,budget,mode)
            if active:
                active["state"] = "翌日待ち"
                orders.append(active)
                bars = [Bar(**quotes[day][active["code"]])]
        peak = max(peak,equity)
        worst = max(worst,(peak-equity)/peak)
        months[day[:7]] = equity
        if detail:
            daily.append([day,num(cash),num(equity)])
    pnl = [o["pnl"] for o in orders if "sold" in o]
    marked = equity-cash-active["cost"] if active and "fill" in active else D(0)
    if sum(pnl)+marked != equity-CAPITAL:
        raise ValueError("売買明細と口座が一致しません")
    changes = [v-p for v,p in zip(months.values(),[CAPITAL,*months.values()])]
    top = sorted([p for p in pnl if p > 0],reverse=True)
    losses = [o for o in orders if "pnl" in o and -o["pnl"]>o["bound"]]
    report = dict(net=num(equity-CAPITAL), trades=len(pnl), wins=len(top), dd=num(worst*100),
                  worst_month=num(min(changes)), positive=sum(x>0 for x in changes),
                  no_best=num(equity-CAPITAL-sum(top[:1])), no_two=num(equity-CAPITAL-sum(top[:2])),
                  worst_trade=num(min(pnl,default=0)), fees=num(paid), over=len(losses),
                  halted=halted, marked=num(marked), submitted=len(orders),
                  sizes=dict(Counter(str(o["n"]) for o in orders if "fill" in o)))
    if detail:
        report.update(orders=[{k:num(v) if isinstance(v,D) else v for k,v in o.items()} for o in orders],
                      daily=daily,months=dict(zip(months,map(num,changes))))
    return report


def stable(r):
    return (r["dd"]<=5 and r["no_two"]>0 and
            all(r[y]["trades"]>=15 and r[y]["net"]>0 for y in ("early","late")) and
            all(r[k]["net"]>0 for k in ("high","double","strict","cost")))


def run(work):
    original,base = entry.load_inputs(work)
    all_days = candidates(original)
    early,late = [candidates(entry.interval(original,t)) for t in (True,False)]
    if not (early[0] and late[0]):
        raise ValueError("両期間が必要です")
    result = []
    for size in (*LOTS,*ODD):
        for budget in BUDGETS:
            r = replay(all_days,size,budget,detail=True)
            r.update(size=size,budget=budget,odd=size in ODD)
            for label,kw in (("high",dict(high=True)), ("double",dict(mode="double")),
                             ("strict",dict(strict=True)), ("halt",dict(halt=True)),
                             ("cost",dict(mode="spread" if r["odd"] else "tier"))):
                r[label] = replay(all_days,size,budget,**kw)
            if not r["odd"]:
                r["zero"] = replay(all_days,size,budget,mode="zero")
            r["early"] = replay(early,size,budget)
            r["late"] = replay(late,size,budget)
            r["stable"] = stable(r)
            result.append(r)
    ref = next(r for r in result if r["size"]==100 and r["budget"]=="2%")
    with entry.accounts.assumptions(capital=int(CAPITAL)):
        prev = entry.rerun(original,"value")
    if (ref["trades"] != prev["trades"] or ref["net"] != prev["net"] or
            ref["daily"] != [[d["day"],d["cash"],d["equity"]] for d in prev["days"]]):
        raise ValueError("従来の10万円口座と一致しません")
    packet = dict(first=base["first"],last=base["last"],days=base["sessions"],capital=int(CAPITAL),
                  prior=digest(base),features=digest(checked(work/"entry-features.json")),results=result)
    lock(work/"sizing.json",packet)
    for odd in (False,True):
        rows = [r for r in result if r["odd"]==odd]
        for field in ("net","cost"):
            best = max(rows,key=lambda r:r[field] if field=="net" else r[field]["net"])
            print("odd",odd,field,best["size"],best["budget"],best["net"],best["cost"]["net"])
        print("stable",[(r["size"],r["budget"],r["net"]) for r in rows if r["stable"]])


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    run(private_folder(parser.parse_args().out))
