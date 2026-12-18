"""全営業日試算の2条件で、3役の週別の差をAIなし・分析単独と照合する。"""
import argparse
from datetime import date
import json
from math import isclose
from pathlib import Path

from paper_trio import ARMS
from paper_weekly import changes
import session_accounts as accounts
from session_features import NAMES
from session_judge import batches
from session_market import qualifies, regime
from session_prices import checked
from session_stop_review import load
from session_switch import POLICY
from swing.forward import digest
from team_inputs import private_folder


def restore(work, pool, prices):
    """保存済み分類だけを使い、元の回答・利用記録の指紋を再現する。"""
    answers, logs = {}, []
    for i, group in enumerate(batches(pool)):
        packet = checked(work/"answers"/f"{i:03d}"/"classified.json")
        if set(packet["rows"]) != {key for key, _ in group} or len(packet["logs"]) != 3:
            raise ValueError("分類済みの回答か試行数が一致しません")
        answers.update(packet["rows"])
        logs.extend(packet["logs"])
    base = checked(work/"all-sessions.json")
    features = checked(work/"entry-features.json")
    tape = checked(work/"joint-market.json")["market"]
    if (base["proof"] != digest([logs, answers]) or base["calls"] != len(logs)
            or features["source"] != digest(pool) or features["names"] != NAMES
            or list(features["rows"]) != pool["calendar"] or list(tape) != pool["calendar"]):
        raise ValueError("元の試算と分類・営業日・条件が一致しません")
    selected = {name: {} for name in ("value", "switch")}
    for day in pool["calendar"]:
        market = tape[day]
        if market["primary"] != regime(market["five"]):
            raise ValueError("相場の区分が不正です")
        filters = {"value": "value", "switch": POLICY[market["primary"]]}
        firms = pool["periods"][day]
        flags = features["rows"][day]
        for row in firms:
            code = row["code"]
            qualifies(prices[day][code], row["screen"], flags[code]["checks"])
            if not isclose(flags[code]["values"]["market5"], market["five"], abs_tol=1e-8):
                raise ValueError("判定日の相場が一致しません")
        for name, key in filters.items():
            selected[name][day] = [r for r in firms if key and flags[r["code"]]["checks"][key]]
    return selected, answers


def weekly(states, report):
    weeks = {}
    for i, state in enumerate(states):
        day = state["date"]
        year, number, _ = date.fromisoformat(day).isocalendar()
        group = weeks.setdefault(f"{year}-W{number:02d}", dict(
            first=day, net=0, fees=0, fills=0, exits=0, submitted=0, unfilled=0, gap_cancelled=0))
        group["last"] = day
        if i:
            step = changes(states[i-1], state, day)
            for field in ("net", "fees", "fills", "exits", "unfilled", "gap_cancelled"):
                group[field] += step[field]
        group["holding"] = bool(state["account"]["active"])
        group["pending"] = bool(state["order"])
        group["submitted"] += int(group["pending"])
    for group in weeks.values():
        for field in ("net", "fees"):
            group[field] = round(group[field], 5)
    if sum(g["unfilled"] + g["gap_cancelled"] for g in weeks.values()) != report["unfilled"]:
        raise ValueError("未成立・寄り付き取消の件数が一致しません")
    for field, total in (("net", report["net"]), ("fees", report["fees"]), ("exits", report["trades"]),
                         ("submitted", report["submitted"]), ("fills", report["trades"] + int(report["active"]))):
        if not isclose(sum(g[field] for g in weeks.values()), total, abs_tol=.001):
            raise ValueError("週別集計と通算口座が一致しません")
    return weeks


def contrast(lead, other):
    def fills(report):
        return {(o["signal"], o["code"]) for o in report["orders"] if "fill" in o}

    a, b = fills(lead), fills(other)
    status = "no_fills" if not a or not b else "identical_fills" if a == b else "compared"
    gaps = {k: round(v["net"] - other["weeks"][k]["net"], 5) for k, v in lead["weeks"].items()}
    delta = round(lead["net"] - other["net"], 5)
    if not isclose(sum(gaps.values()), delta, abs_tol=.001):
        raise ValueError("週別の差額と期間差額が一致しません")
    best = max(gaps, key=gaps.get)
    return dict(status=status, delta=delta, lead_only=len(a-b), control_only=len(b-a),
                better=sum(x > 0 for x in gaps.values()), worse=sum(x < 0 for x in gaps.values()),
                tied=sum(x == 0 for x in gaps.values()), weeks=gaps,
                best_week=best if gaps[best] > 0 else None,
                without_best=round(delta-gaps[best], 5) if len(gaps)>1 and gaps[best]>0 else None)


def compare(days, periods, quotes, answers, saved):
    results = {}
    for arm in ARMS:
        states = accounts.simulate(arm, dict(calendar=days, periods=periods), quotes, answers)
        report = accounts.report(states)
        if (report["net"] != saved["arms"][arm]["net"]
                or arm == "lead" and report["orders"] != saved["orders"]):
            raise ValueError("元の方式別損益または3役の注文と一致しません")
        results[arm] = dict(report, weeks=weekly(states, report))
    return dict(versus={a: contrast(results["lead"], results[a]) for a in ("rule", "single")},
                accounts={a: {k: r[k] for k in ("net", "drawdown", "submitted", "trades",
                                                 "unfilled", "fees", "weeks")} for a, r in results.items()})


def run(work):
    pool, prices, saved, stamp = load(work)
    quotes = prices["prices"]
    selected, answers = restore(work, pool, quotes)
    return dict(stage="retrospective", source=stamp, model_calls=0,
                **{name: compare(pool["calendar"], rows, quotes, answers, saved[name])
                   for name, rows in selected.items()})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run(private_folder(args.out)), ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, KeyError, OSError, TypeError, IndexError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
