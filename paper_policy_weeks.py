"""採点後に1週ずつ3役の判断を対照に戻し、後続の資金・保有への影響も再生する。"""
import argparse
from datetime import datetime
import json
from pathlib import Path

from paper_policy_stress import material
import paper_trio as trio
from paper_weekly import same
import session_accounts as accounts
from session_weekly_effects import contrast, weekly
from swing.forward import JST, digest
from team_session import Pending


def simulate(samples, trace, policy, control, first, last):
    history = []
    for sample, day in zip(samples, trace, strict=True):
        d, tomorrow, market, firms, answers, expired = sample
        if d != day["day"] or (expired and day[policy]):
            raise ValueError("採点時の営業日と対象候補が一致しません")
        selected = {k: firms[k] for k in day[policy]}
        wallet = trio.advance(history[-1] if history else None, d, market)
        arm = control if first <= d <= last else "lead"
        item = trio.allocate(arm, wallet, d, selected, answers, market)
        history.append(dict(item, date=d, next=tomorrow))
    accounts.audit_cash(history)
    result = accounts.report([*history[:-1], dict(history[-1], next=None)])
    result["weeks"] = weekly(history, result)
    result["pending"] = bool(history[-1]["order"])
    return result


def changed(a, b, key):
    def index(wallet):
        return {o[key]: o["code"] for o in wallet["orders"] if key in o}
    left, right = index(a), index(b)
    return sorted(d for d in left.keys() | right.keys() if left.get(d) != right.get(d))


def pair(samples, trace, policy, group, arm, limited):
    lead = group["lead"]
    control = group[arm]
    gap = contrast(lead, control)
    weeks = {}
    for name, period in lead["weeks"].items():
        first, last = period["first"], period["last"]
        trial = simulate(samples, trace, policy, arm, first, last)
        delta = round(lead["net"] - trial["net"], 5)
        remaining = round(trial["net"] - control["net"], 5)
        same(delta + remaining, gap["delta"])
        orders = changed(lead, trial, "signal")
        if any(d < first for d in orders):
            raise ValueError("比較週より前の注文が変化しました")
        weeks[name] = dict(marked_gap=gap["weeks"][name], lead_effect=delta,
                           remaining=remaining, net=trial["net"], drawdown_pct=trial["drawdown"],
                           changed_orders=[d for d in orders if d <= last],
                           later_orders=[d for d in orders if d > last],
                           changed_fills=changed(lead, trial, "fill"),
                           pending=trial["pending"], active=trial["active"])
    comparable = not limited and gap["status"] == "compared" and len(weeks) > 1
    return dict(status=gap["status"], delta=gap["delta"], weeks=weeks,
                min_remaining=min(w["remaining"] for w in weeks.values()) if comparable else None)


def analyze(report, samples):
    trace = report["days"]
    limited = bool(report["expired"] or report["missing_answers"])
    results = {}
    for policy, group in report["accounts"].items():
        # 同じ入口で全日を同じ方式にそろえ、注文と週別内訳まで元の6口座と照合する。
        for arm in trio.ARMS:
            wallet = simulate(samples, trace, policy, arm, trace[0]["day"], trace[-1]["day"])
            if digest(wallet) != digest(group[arm]):
                raise ValueError("採点時の口座を再現できません")
        results[policy] = {arm: pair(samples, trace, policy, group, arm, limited)
                           for arm in ("single", "rule")}
    return dict(stage="post_score" if "lock_sha" in report else "synthetic", source=digest(report),
                model_calls=0, incomplete_coverage=limited, policies=results)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path)
    parser.add_argument("--start")
    parser.add_argument("--sha")
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args(argv)
    try:
        report, samples = material(args, datetime.now(JST))
        print(json.dumps(analyze(report, samples), allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, Pending) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
