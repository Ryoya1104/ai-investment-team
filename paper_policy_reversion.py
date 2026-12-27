"""決算見送り後の3役を基準に、指定した判断週だけ対照へ戻す事後検算。"""
from paper_policy_cost import adjust
from paper_policy_stress import changed
from paper_policy_weeks import simulate
from paper_weekly import same
from swing.forward import digest


def replay_pair(samples, policy, arm, after, reference, costs, target, attribution, *, control_policy=None):
    # 決算見送りの検算では選考対象だけ、AIの検算では判断役だけを戻す。
    lead = after["accounts"][policy]["lead"]
    control_policy = control_policy or policy
    control = reference["accounts"][control_policy][arm]
    trace = after["days"]
    first, last = trace[0]["day"], trace[-1]["day"]
    for baseline, wallet, role, method in ((after, lead, "lead", policy),
                                           (reference, control, arm, control_policy)):
        restored = simulate(samples, baseline["days"], method, role, first, last)
        if digest(restored) != digest(wallet):
            raise ValueError("週の切替前に対照口座を再現できません")
    actual = costs["filtered"]["accounts"][policy]["lead"]
    same(lead["net"] - actual["ai_yen"], actual["net_yen"])
    same(control["net"] - target["ai_yen"], target["net_yen"])
    total = round(actual["net_yen"] - target["net_yen"], 5)
    same(total, attribution["delta"] if arm == "lead" else attribution["net_yen"])
    weeks = {}
    for name, period in lead["weeks"].items():
        start, end = period["first"], period["last"]
        # 条件を戻す週だけ対照の候補を使い、前週からの保有と余力はそのまま引き継ぐ。
        selected = [{**day, policy: other[control_policy]} if start <= day["day"] <= end else day
                    for day, other in zip(trace, reference["days"], strict=True)]
        trial = simulate(samples, selected, policy, arm, start, end)
        orders = changed(lead, trial, "signal")
        fills = changed(lead, trial, "fill")
        if any(d < start for d in orders) or any(d <= start for d in fills):
            raise ValueError("判断を切り替える前の注文・約定が変化しました")
        # 一部の週だけ対照に戻しても、期間契約のAI費は全額残す。
        marked = adjust(trial, 0, actual["ai_yen"])
        remaining = round(marked["net_yen"] - target["net_yen"], 5)
        effect = round(lead["net"] - trial["net"], 5)
        same(total, remaining + effect)
        direct = attribution["weeks"][name]["net"]
        weeks[name] = dict(attributed=direct, effect=effect, remaining=remaining,
                           path_delta=round(direct - effect, 5), net_yen=marked["net_yen"],
                           drawdown_pct=marked["drawdown_pct"], active=trial["active"], pending=trial["pending"],
                           changed_orders=[d for d in orders if d <= end],
                           later_orders=[d for d in orders if d > end], changed_fills=fills)
    comparable = attribution["comparable"] and len(weeks) > 1
    return dict(total=total, weeks=weeks, comparable=comparable,
                minimum_remaining=min(w["remaining"] for w in weeks.values()) if comparable else None)


def analyze(samples, policy, before, after, costs, attribution):
    result = {}
    for name, arm in (("calendar", "lead"), ("single", "single"), ("rule", "rule")):
        calendar = name == "calendar"
        target = costs["original" if calendar else "filtered"]["accounts"][policy][arm]
        detail = attribution["effect"]["lead"] if calendar else attribution["filtered"][arm]
        result[name] = replay_pair(samples, policy, arm, after, before if calendar else after,
                                   costs, target, detail)
    return result


def combine(results, totals, weeks):
    """同じ判断週に属する部分だけを各期で再生し、他の期間はそのまま残す。"""
    groups = {}
    for result, delta in zip(results, totals["deltas"], strict=True):
        same(result["total"], delta)
        for name, row in result["weeks"].items():
            same(row["remaining"] + row["effect"], delta)
            groups.setdefault(name, []).append(row)
    if groups.keys() != weeks.keys():
        raise ValueError("再生した判断週と週別集計が異なります")
    rows = {}
    for name, week in weeks.items():
        parts = groups[name]
        if len(parts) != week["periods"]:
            raise ValueError("期間境界の判断週に過不足があります")
        same(sum(p["attributed"] for p in parts), week["net"])
        effect = round(sum(p["effect"] for p in parts), 5)
        remaining = round(totals["total"] - effect, 5)
        dates = {key: [day for p in parts for day in p[key]]
                 for key in ("changed_orders", "later_orders", "changed_fills")}
        if any(days != sorted(set(days)) for days in dates.values()):
            raise ValueError("再生した変更日が重複または逆転しています")
        rows[name] = dict(effect=effect, remaining=remaining,
                          path_delta=round(week["net"] - effect, 5), **dates)
    comparable = totals["comparable"] and len(rows) > 1
    return dict(weeks=rows, comparable=comparable,
                minimum_remaining=min(r["remaining"] for r in rows.values()) if comparable else None,
                reversed=[w for w,r in rows.items() if r["remaining"] * totals["total"] < 0] if comparable else None)
