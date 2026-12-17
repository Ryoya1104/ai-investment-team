"""相場の判定日ごとに新規購入の条件を切り替え、既存の4口座と比較する。"""
import argparse
from math import isclose
from pathlib import Path

import session_entry as entry
import session_market as market
from session_accounts import assumptions
from session_prices import lock
from swing.forward import digest
from team_inputs import private_folder

POLICY = {"上昇":"value", "横ばい":"risk", "下落":None}
LIMITED = {"上昇":"value", "横ばい":"value", "下落":None}
UP_ONLY = {"上昇":"value", "横ばい":None, "下落":None}
LABELS = {**market.LABELS, "switch":"相場で切替"}


def select(part, tape, policy=POLICY, field="primary"):
    days, periods, features, quotes, answers = part
    filtered = {}
    for d in days:
        key = policy[tape[d][field]]
        filtered[d] = [r for r in periods[d] if key and features[d][r["code"]]["checks"][key] is True]
    return days, filtered, features, quotes, answers


def verify(orders, features, tape):
    for order in orders:
        d = order["signal"]
        rule = POLICY[tape[d]["primary"]]
        if rule is None or not features[d][order["code"]]["checks"][rule]:
            raise ValueError("判定日の条件と注文が不一致です")
        if order.get("fill") and not d < order["fill"] == order["due"]:
            raise ValueError("翌営業日以外の購入があります")


def compare(part, tape, previous):
    selected = select(part,tape)
    run = entry.rerun(selected, "all")
    verify(run["orders"], part[2], tape)
    stats = entry.metrics(run)
    if not isclose(sum(stats["months"].values()), stats["net"], abs_tol=1e-5):
        raise ValueError("月次の増減と口座損益が不一致です")
    with assumptions(fee_bps=10):
        higher = entry.rerun(selected,"all")["net"]
    diagnostics = entry.diagnostics(selected,"all")
    if diagnostics["orders"] != run["orders"] or diagnostics["arms"]["lead"]["net"] != stats["net"]:
        raise ValueError("検算した注文・損益が異なります")
    row = dict(stats, **diagnostics, higher=higher,
               primary=market.grouped(run,part[0],tape,"primary"))
    variants = {}
    for key,policy,field in (("limited",LIMITED,"primary"), ("up",UP_ONLY,"primary"),
                             ("alternate",POLICY,"alternate")):
        variants[key] = entry.metrics(entry.rerun(select(part,tape,policy,field),"all"))
    delta = entry.compare_months(row, previous["value"])
    return dict(accounts=dict(previous,switch=row), variants=variants, delta=delta, daily=run["days"])


def run(folder, work):
    # 再生結果が保存済みの比較と異なるときは market.run の固定記録照合で停止。
    prior = market.run(folder,work)
    inputs, base = entry.load_inputs(work)
    if list(prior["market"]) != inputs[0] or len(inputs[0]) != base["sessions"]:
        raise ValueError("営業日が一致しません")
    parts = dict(full=inputs, train=entry.interval(inputs,True), test=entry.interval(inputs,False))
    results = {k:compare(p,prior["market"],prior["results"][k]["accounts"]) for k,p in parts.items()}
    packet = dict(source=digest(prior), policy=POLICY, first=base["first"], last=base["last"],
                  rules=base["rules"], results=results)
    lock(work/"switch.json",packet)
    for k,r in results.items():
        s = r["accounts"]["switch"]
        print(k,s["net"],s["wins"],s["trades"],s["dd"],s["higher"],s["no_best"],s["no_two"],
              s["arms"],{a:b["net"] for a,b in r["variants"].items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    run(private_folder(args.folder),private_folder(args.out))
