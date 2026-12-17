"""同じ候補に2条件を課し、判定日ごとの相場と売買結果を照合する。"""
import argparse
from math import isclose, isfinite
from pathlib import Path

from earnings_study import read
import light_day
from session_accounts import assumptions
import session_entry as entry
from session_features import BASE, BENCH, ratios
from session_prices import checked, lock
from swing.bars import Bar
from swing.forward import digest
import team_history
from team_inputs import private_folder

LABELS = {"all":"追加条件なし", "value":"売買代金のみ", "risk":"初期幅のみ", "both":"2条件併用"}
STATES = ("上昇", "横ばい", "下落")
TERMS = {"full":"通算", "train":"2025年", "test":"2026年"}


def regime(pct):
    if not isfinite(pct):
        raise ValueError("相場の騰落率を確認してください")
    return STATES[0] if pct >= 1 else STATES[2] if pct <= -1 else STATES[1]


def warmup(folder, start):
    spec = read(folder/"plan"/(BASE+".json"))
    audit = read(folder/"audit"/(BASE+".json"))
    if audit.pop("checksum") != digest(audit) or audit["plan"] != digest(spec):
        raise ValueError("基準ETFの保管記録が不一致です")
    i = spec["calendar"].index(start)
    bars = []
    for d in spec["calendar"][i-24:i]:
        snapshot, checksum = team_history.read_snapshot(team_history.files(folder/"cache",d)[1], d)
        if checksum.hex() != audit["days"][d][1]:
            raise ValueError("準備期間の日足が変更されています")
        bars.append(light_day.checked_bar(light_day.index_rows(snapshot["rows"],d)[BENCH]))
    if len(bars) != 24 or not all(bars):
        raise ValueError("基準ETFの準備期間が不足しています")
    return bars


def qualifies(quote, screen, flags):
    price = screen["limit"]
    if not 0 < screen["stop"] < price or not isfinite(quote["value"]):
        raise ValueError("初期損切りまたは売買代金が不正です")
    value = quote["value"] >= 100_000_000
    risk = (price-screen["stop"])*100 <= price*3
    if flags["value"] is not value or flags["risk"] is not risk:
        raise ValueError("既存の判定と再計算が不一致です")
    return value and risk


def prepare(inputs, prior):
    days, periods, features, quotes, answers = inputs
    timeline = [b.date for b in prior]+days
    if timeline != sorted(set(timeline)) or len(prior) != 24:
        raise ValueError("基準ETFの日付が不正です")
    history = list(prior)
    market, observations = {}, {}
    for i,d in enumerate(days):
        history.append(Bar(**quotes[d][BENCH]))
        m = ratios(history[-25:],timeline[i:i+25])
        market[d] = dict(five=m["five"], ma=m["ma"], primary=regime(m["five"]), alternate=regime(m["ma"]))
        observations[d] = {}
        for r in periods[d]:
            c = r["code"]
            f = features[d][c]
            if not all(isclose(f["values"][a],m[b],abs_tol=1e-8) for a,b in (("market5","five"),("market","ma"))):
                raise ValueError("審査日の相場データと不一致です")
            both = qualifies(quotes[d][c], r["screen"], f["checks"])
            observations[d][c] = dict(f, checks=dict(f["checks"],both=both))
    return (days,periods,observations,quotes,answers), market


def stats(orders):
    pnl = [o["pnl"] for o in orders if "sold" in o]
    n = len(pnl)
    wins = sum(p > 0 for p in pnl)
    return dict(submitted=len(orders), closed=n, wins=wins, rate=100*wins/n if n else None,
                net=round(sum(pnl),5), mean=sum(pnl)/n if n else None,
                unfilled=sum("fill" not in o and o["due"] is not None for o in orders),
                pending=sum(o["due"] is None for o in orders),
                held=sum("fill" in o and "sold" not in o for o in orders))


def grouped(result, days, market, field):
    groups = {}
    for label in STATES:
        selected = [o for o in result["orders"] if market[o["signal"]][field] == label]
        groups[label] = dict(stats(selected),days=sum(market[d][field] == label for d in days))
    expected = dict(days=len(days), wins=result["wins"], closed=result["trades"], net=result["realized"],
                    unfilled=result["unfilled"], held=int(result["active"]), submitted=result["submitted"])
    for key, total in expected.items():
        if not isclose(sum(g[key] for g in groups.values()),total,abs_tol=0.00001):
            raise ValueError(f"相場別の{key}の合計が口座と一致しません")
    return groups


def only(inputs, market, state):
    days, periods, features, quotes, answers = inputs
    subset = {d:periods[d] if market[d]["primary"] == state else [] for d in days}
    return entry.metrics(entry.rerun((days,subset,features,quotes,answers),"both"))


def analyze(part, market, original):
    results = {}
    for key in LABELS:
        run = entry.rerun(part,key)
        row = entry.metrics(run)
        with assumptions(fee_bps=10):
            row["higher"] = entry.rerun(part,key)["net"]
        diag = entry.diagnostics(part,key)
        if key != "both" and (diag != original[key]):
            raise ValueError("単独条件の注文または検算結果が変わっています")
        results[key] = dict(row, **diag, primary=grouped(run,part[0],market,"primary"),
                            alternate=grouped(run,part[0],market,"alternate"))
    return dict(accounts=results, restricted={s:only(part,market,s) for s in STATES})


def run(folder, work):
    inputs, base = entry.load_inputs(work)
    study = checked(work/"entry-study.json")
    prior = checked(work/"entry-detail.json")
    if digest(base) != study["source"] or digest(study) != prior["source"]:
        raise ValueError("前回の比較と不一致です")
    inputs, market = prepare(inputs,warmup(folder,inputs[0][0]))
    parts = dict(full=inputs,train=entry.interval(inputs,True),test=entry.interval(inputs,False))
    reports = {k:analyze(part,market,prior["detail"][k]["conditions"]) for k,part in parts.items()}
    packet = dict(source=digest(prior), market=market, results=reports)
    lock(work/"joint-market.json",packet)
    for k, report in reports.items():
        both = report["accounts"]["both"]
        print(k, both["trades"], both["wins"], both["net"], both["dd"], both["primary"])
    return packet


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    run(private_folder(args.folder),private_folder(args.out))
