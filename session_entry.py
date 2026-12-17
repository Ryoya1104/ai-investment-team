"""419営業日の模擬記録に対する追加購入条件の事後研究。保存済みの回答だけを使う。"""
import argparse
from pathlib import Path
from random import Random
from statistics import median

import paper_book
import session_accounts as accounts
from session_features import CUTOFF, NAMES, UNITS
from session_prices import checked, lock
from swing.forward import digest
from team_inputs import private_folder

MIN_CLOSED = 15
BASELINE = "all"


def by_condition(trades, features):
    # 既存取引の内訳。追加条件を課した再生とは別に計算する。
    closed = [o for o in trades if "sold" in o]
    rows = [features[o["signal"]][o["code"]] for o in closed]
    profits = [o["pnl"] for o in closed]
    split = {}
    for k in NAMES:
        split[k] = {}
        for label, flag in (("yes", True), ("no", False), ("missing", None)):
            group = [p for r, p in zip(rows, profits) if r["checks"][k] is flag]
            split[k][label] = dict(n=len(group), wins=sum(p > 0 for p in group), net=round(sum(group), 5))
    centers = {}
    for k in UNITS:
        centers[k] = {}
        for label, direction in (("win", 1), ("loss", -1)):
            values = [r["values"][k] for r, p in zip(rows, profits) if p*direction > 0]
            centers[k][label] = median(values) if values else None
    return dict(split=split, medians=centers)


def rerun(inputs, key, arm="lead", **options):
    days, periods, features, quotes, answers = inputs
    filtered = {d:[r for r in periods[d] if key == BASELINE or features[d][r["code"]]["checks"][key] is True]
                for d in days}
    states = accounts.simulate(arm, dict(calendar=days, periods=filtered), quotes, answers, **options)
    return accounts.report(states)


def metrics(report):
    closed = [o for o in report["orders"] if "sold" in o]
    pnl = [o["pnl"] for o in closed]
    profitable = [p for p in pnl if p > 0]
    negative = [-p for p in pnl if p < 0]
    changes = {m:t["change"] for m,t in report["months"].items()}
    return dict(net=report["net"], wins=report["wins"], trades=len(closed), fees=report["fees"],
                dd=report["drawdown"], submitted=report["submitted"], unfilled=report["unfilled"],
                open_pnl=report["unrealized"], active=report["active"], realized=report["realized"],
                profit_factor=round(sum(profitable)/sum(negative), 4) if negative else None,
                positive=sum(x > 0 for x in changes.values()), months=changes,
                symbols=len({o["code"] for o in closed}),
                gains=round(sum(profitable), 5), losses=round(sum(negative), 5),
                no_best=round(report["net"]-max(profitable, default=0), 5))


def passes(row, base):
    return (row["trades"] >= MIN_CLOSED and row["no_best"] > 0
            and row["higher"] > 0 and row["net"] > base["net"])


def choose(rows):
    eligible = [k for k in rows if k != BASELINE and passes(rows[k], rows[BASELINE])]
    return max(eligible, key=lambda k:rows[k]["no_best"], default=None)


def compare_months(row, base):
    # 月別損益の差をペアで復元抽出。少数月のばらつきの目安に限る。
    gap = [round(v-base["months"][m], 5) for m,v in row["months"].items()]
    rng = Random(1217)
    samples = sorted(sum(rng.choices(gap, k=len(gap))) for _ in range(4000))
    return dict(better=sum(x > 0 for x in gap), worse=sum(x < 0 for x in gap),
                low=round(samples[100], 2), high=round(samples[3899], 2),
                drop_month=round(row["net"]-max(row["months"].values()), 5))


def evaluate(inputs):
    rows = {}
    for key in (BASELINE, *NAMES):
        row = rows[key] = metrics(rerun(inputs, key))
        with accounts.assumptions(fee_bps=10):
            row["higher"] = rerun(inputs, key)["net"]
        row.update(compare_months(row, rows[BASELINE]))
        row["pass"] = passes(row, rows[BASELINE])
    return rows


def load_inputs(work):
    pool = checked(work/"pool.json")
    prices = checked(work/"prices.json")
    study = checked(work/"all-sessions.json")
    features = checked(work/"entry-features.json")
    answers, logs = accounts.replay(work, pool)
    if (digest(prices) != pool["prices"] or digest(pool) != study["pool"] or features["source"] != digest(pool)
            or study["proof"] != digest([logs, answers]) or features["names"] != NAMES
            or study["rules"] != paper_book.RULES or list(features["rows"]) != pool["calendar"]):
        raise ValueError("既存の資料、条件、回答の照合に失敗しました")
    return (pool["calendar"], pool["periods"], features["rows"], prices["prices"], answers), study


def interval(inputs, training):
    days, periods, features, quotes, answers = inputs
    keys = [d for d in days if (d < CUTOFF) == training]
    return (keys, {d:periods[d] for d in keys}, {d:features[d] for d in keys},
            {d:quotes[d] for d in keys}, answers)


def train(inputs):
    part = interval(inputs, True)
    rows = evaluate(part)
    return dict(cutoff=CUTOFF, last=part[0][-1], criteria=NAMES, minimum=MIN_CLOSED,
                rows=rows, selected=choose(rows))

def separate_trades(inputs):
    """資金の重複を許す独立試算。金額は合算して口座損益としない。"""
    days, periods, features, quotes, answers = inputs
    rows = []
    horizon = paper_book.RULES["days"]
    for i, d in enumerate(days[:-horizon]):
        for r in periods[d]:
            if answers[r["evidence"]]["統括"]["評価"] != "候補":
                continue
            dates = days[i:i+horizon+1]
            packet = {t:([r] if t == d else []) for t in dates}
            result = rerun((dates, packet, features, {t:quotes[t] for t in dates}, answers), BASELINE)
            rows.append((result, features[d][r["code"]]["checks"]))
    def stats(items):
        profits = [s["realized"] for s in items if s["trades"]]
        return dict(signals=len(items), filled=len(profits), open=sum(s["active"] for s in items),
                    wins=sum(x>0 for x in profits), mean=round(sum(profits)/len(profits), 2) if profits else None)
    return {key:{label:stats([s for s,f in rows if f[key] is flag])
                 for flag,label in ((True,"yes"),(False,"no"),(None,"missing"))} for key in NAMES}


def diagnostics(part, key):
    original = rerun(part, key)
    outcomes = {}
    for arm in ("rule", "single", "lead"):
        standard = rerun(part, key, arm)
        strict = rerun(part, key, arm, strict_fill=True)
        with accounts.assumptions(path="high_first"):
            high = rerun(part, key, arm)
        outcomes[arm] = dict(net=standard["net"], strict=strict["net"], high=high["net"])
    best = sorted([o["pnl"] for o in original["orders"] if o.get("pnl", 0)>0], reverse=True)
    return dict(arms=outcomes, no_two=round(original["net"]-sum(best[:2]), 5),
                orders=original["orders"])


def inspect(inputs, output):
    selected = output["train"]["selected"]
    keys = [BASELINE] + [k for k in NAMES if output["train"]["rows"][k]["pass"] and output["test"][k]["pass"]]
    if selected and selected not in keys:
        keys.append(selected)
    extras = {}
    for name, part in (("train",interval(inputs,True)), ("test",interval(inputs,False)), ("full",inputs)):
        extras[name] = dict(separate=separate_trades(part), conditions={k:diagnostics(part,k) for k in keys})
    return dict(source=digest(output), detail=extras)


def run(work):
    inputs, study = load_inputs(work)
    model = train(inputs)
    lock(work/"entry-train.json", model)
    print("前半で選定", model["selected"], flush=True)
    test = evaluate(interval(inputs, False))
    full = evaluate(inputs)
    basic = {}
    for arm, original in study["results"].items():
        result = rerun(inputs, BASELINE, arm)
        if any(original[k] != v for k,v in result.items()):
            raise ValueError("元の売買または残高を再現できません")
        basic[arm] = by_condition(result["orders"], inputs[2])
    output = dict(train=model, test=test, full=full, base=basic, source=digest(study))
    lock(work/"entry-study.json", output)
    lock(work/"entry-detail.json", inspect(inputs, output))
    for k in (BASELINE, *NAMES):
        print(k, *[(r[k]["trades"], round(r[k]["net"]), r[k]["pass"]) for r in (model["rows"],test,full)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    run(private_folder(parser.parse_args().out))
