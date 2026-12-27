"""決算見送り後の3役を対象に、直前の20日だけで次の20日の方式を選ぶ研究。"""
from paper_weekly import same


def rates(saved):
    report = saved["report"]
    fees = sorted(map(int, report["rates"]))
    if report["incomplete_coverage"] or len(fees) != 2:
        raise ValueError("回答と期限がそろった異なる2つの費用条件が必要です")
    return fees


def choose(previous):
    """評価先の情報を受け取らない。費用増で差が消える場合は売買代金方式を維持する。"""
    fees = rates(previous)
    gaps = []
    comparable = True
    for fee in fees:
        pair = previous["report"]["rates"][str(fee)]["filtered"]["primary"]
        comparable = comparable and pair["status"] == "compared"
        gaps.append(pair["net_gap_yen"])
    switch = comparable and min(gaps) > 0
    return dict(policy="switch" if switch else "value", fees=fees, prior_gaps=gaps,
                prior_comparable=comparable)


def evaluate(choice, current):
    if choice["fees"] != rates(current):
        raise ValueError("直前期と評価期の費用条件が異なります")
    group = current["report"]["rates"][str(choice["fees"][-1])]["filtered"]
    a, b = (group["accounts"][p]["lead"] for p in ("switch", "value"))
    same(a["net_yen"] - b["net_yen"], group["primary"]["net_gap_yen"])
    same(a["ai_yen"], b["ai_yen"])
    account = group["accounts"][choice["policy"]]["lead"]
    net = account["net_yen"]
    return dict(choice, net_yen=net, drawdown_pct=account["drawdown_pct"],
                versus_value=round(net - b["net_yen"], 5), versus_switch=round(net - a["net_yen"], 5),
                status=group["primary"]["status"])


def walk(results):
    if len(results) < 2:
        raise ValueError("選択用と評価用の期間が必要です")
    tests = [evaluate(choose(previous), current) for previous, current in zip(results, results[1:])]
    totals = {key: round(sum(r[key] for r in tests), 5)
              for key in ("net_yen", "versus_value", "versus_switch")}
    for policy in ("value", "switch"):
        different = [r for r in tests if r["policy"] != policy]
        totals["comparable_"+policy] = bool(different) and all(r["status"] == "compared" for r in different)
    return dict(stage="retrospective", tests=tests, **totals)


def lines(report):
    if report is None:
        return ["直前期による方式選択は保留（夜間記録・網羅性・費用条件を確認）"]
    output = ["直前期だけで方式を選ぶ事後検算（決算見送り後・3役、第1期は選択専用）"]
    names = dict(value="売買代金", switch="相場切替")
    for i, row in enumerate(report["tests"], 2):
        prior = "、".join(f"{v:+,.2f}円" for v in row["prior_gaps"])
        reason = "" if row["prior_comparable"] else "（前期の約定差不足）"
        output.append(f'  第{i}期 {names[row["policy"]]}　直前期の基準・指定費用での差 {prior}{reason}'
                      f'　評価期の費用込み損益 {row["net_yen"]:+,.2f}円　最大下落率 {row["drawdown_pct"]:.3f}%')
    output.append(f'  評価期合計 {report["net_yen"]:+,.2f}円')
    for policy, name in names.items():
        note = "" if report["comparable_"+policy] else "　比較保留（同じ方式または約定差不足）"
        output.append(f'  全評価期を{name}に固定した場合との差 {report["versus_"+policy]:+,.2f}円{note}')
    return output
