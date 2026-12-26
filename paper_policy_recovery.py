"""夜間に復旧した日の新規判断だけを止め、決算見送り後の6口座を再生する。"""
from paper_policy_attribution import outcomes
from paper_policy_cost import adjust
from paper_policy_replay import compare
from paper_policy_stress import changed
from paper_weekly import same
from session_weekly_effects import contrast


def account(original, trial, price, days):
    if adjust(original, 0, price["ai_yen"]) != price:
        raise ValueError("復旧日を外す前の口座と追加採点が一致しません")
    marked = adjust(trial, 0, price["ai_yen"])
    gap = contrast(original, trial)
    same(price["net_yen"] - marked["net_yen"], gap["delta"])
    orders = changed(original, trial, "signal")
    fills = changed(original, trial, "fill")
    old, new = outcomes(original), outcomes(trial)
    skipped = sorted(d for d, _ in old if d in days)
    later = [d for d in orders if d not in days]
    if (any(d in days for d, _ in new) or [d for d in orders if d in days] != skipped
            or any(not skipped or d <= skipped[0] for d in later + fills)):
        raise ValueError("復旧日の見送りと注文の変化が一致しません")
    if any(old[k] != new[k] for k in old.keys() & new.keys()):
        raise ValueError("共通の仮注文の結果が一致しません")
    details = {d: row for (d, _), row in old.items() if d in days}
    direct = round(sum(row["net"] or 0 for row in details.values()), 5)
    later_net = sum(row["net"] or 0 for (d, _), row in old.items() if d not in days) - trial["net"]
    same(direct + later_net, gap["delta"])
    return dict(net_yen=marked["net_yen"], drawdown_pct=marked["drawdown_pct"],
                delta=gap["delta"], direct=direct, later=round(gap["delta"] - direct, 5),
                status=gap["status"], skipped_orders=skipped, skipped_outcomes=details, later_orders=later,
                changed_fills=fills, active=trial["active"], pending=trial["pending"])


def analyze(retained, after, accounts, recovered):
    days = set(recovered)
    if not days.issubset(row["day"] for row in after["days"]):
        raise ValueError("対象期間外の復旧日があります")
    # 市場と翌営業日を保持し、既存注文の約定・決済は通常どおり先に処理する。
    samples = []
    for d, tomorrow, market, firms, answers, expired in retained:
        if d in days:
            firms, answers = {}, None
        samples.append((d, tomorrow, market, firms, answers, expired))
    trial = compare(samples)
    return {p: {arm: account(wallet, trial["accounts"][p][arm], accounts[p][arm], days)
                for arm, wallet in group.items()} for p, group in after["accounts"].items()}
