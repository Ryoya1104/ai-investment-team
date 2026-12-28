"""事前固定した選択だけを連続した評価期間で検算する。"""
from team_forward import stamp
from paper_weekly import same
from team_inputs import private_folder
from swing.forward import digest
import paper_policy_protocol as protocol
import paper_policy_transfer as transfer


def verify_choices(studies, plans, results, seals, now):
    # holdout は series の期間検証を使う。単期の固定処理は変更せず共用する。
    from paper_policy_holdout import plan

    if len(seals) != len(studies)-1 or len(set(seals)) != len(seals):
        raise ValueError("第2期から全評価期の異なる指紋を順に指定してください")
    for i, seal in enumerate(seals, 1):
        folder = private_folder(studies[i].out)/"holdout-plan"
        path = folder/(plans[i]["days"][0]+".json")
        if folder.is_symlink() or folder.resolve() != folder or list(folder.glob("*.json")) != [path]:
            raise ValueError("評価期の方式選択記録が必要です")
        saved = protocol.checked(path, seal)
        sealed = stamp(saved["sealed_at"])
        expected = plan(plans[i-1:i+1], results[i-1], sealed)
        if sealed > now or digest(saved) != digest(expected):
            raise ValueError("直前期の採点・次期の方式・固定条件が変わりました")


def compare_fixed(tests, results, policy, fee):
    # 落とすのは成績だけ。次期の方式選択に使った情報と確定済みの選択は変更しない。
    deltas, different, usable = [], [], []
    for test, saved in zip(tests, results[1:], strict=True):
        group = saved["report"]["rates"][str(fee)]["filtered"]
        chosen = test["policy"]
        left, right = (group["accounts"][p]["lead"] for p in (chosen, policy))
        same(left["ai_yen"], right["ai_yen"])
        delta = round(left["net_yen"] - right["net_yen"], 5)
        expected = group["primary"]["net_gap_yen"]
        if chosen == "value":
            expected = -expected
        same(delta, expected if chosen != policy else 0)
        deltas.append(delta)
        different.append(chosen != policy)
        usable.append(chosen == policy or group["primary"]["status"] == "compared")
    total = round(sum(deltas), 5)
    comparable = all(usable) and any(different)
    # 違う方式を選んだ期が残らない場合、0円を優劣の根拠にはできない。
    remaining = []
    if comparable and len(tests) > 1:
        count = sum(different)
        remaining = [round(total - d, 5) if count - int(changed) > 0 else None
                     for d, changed in zip(deltas, different, strict=True)]
    minimum = min(remaining) if remaining and None not in remaining else None
    return dict(total=total, deltas=deltas, comparable=comparable, without_each=remaining,
                minimum_remaining=minimum,
                reversed_without=[i for i, v in enumerate(remaining, 2) if v is not None and v*total < 0]
                if remaining else None)


def robustness(report, results):
    base, fee = report["tests"][0]["fees"]
    output = {}
    for policy in ("value", "switch"):
        rates = {str(b): compare_fixed(report["tests"], results, policy, b) for b in (base, fee)}
        low, high = rates[str(base)], rates[str(fee)]
        same(high["total"], report["versus_"+policy])
        valid = low["comparable"] and high["comparable"]
        minima = [r["minimum_remaining"] for r in rates.values()]
        output[policy] = dict(rates=rates, minimum_remaining=min(minima) if None not in minima else None,
                              reversed_total=low["total"] * high["total"] < 0 if valid else None)
    return output


def summarize(results, periods):
    report = transfer.walk(results)
    report["stage"] = "precommitted"
    for item, period in zip(report["tests"], periods[1:], strict=True):
        item.update(first=period["first"], last=period["last"], source=period["source"])
    report["worst_period_drawdown_pct"] = max(row["drawdown_pct"] for row in report["tests"])
    report["robustness"] = robustness(report, results)
    return report


def lines(report):
    rows = transfer.lines(report)
    rows[0] = "事前固定した方式の評価（決算見送り後・3役、第1期を除外）"
    rows.append(f'  各評価期の最大下落率のうち最も大きい値 {report["worst_period_drawdown_pct"]:.3f}%')
    rows.append("  事後検算　各期の選択を維持し、評価損益だけを1期ずつ除外")
    for policy, name in (("value", "売買代金"), ("switch", "相場切替")):
        item = report["robustness"][policy]
        for fee, comparison in item["rates"].items():
            text = f'    対{name}固定・{fee}bp　合計差 {comparison["total"]:+,.2f}円'
            if not comparison["comparable"]:
                text += "　比較保留"
            elif comparison["minimum_remaining"] is not None:
                text += f'　1期除外の最小差 {comparison["minimum_remaining"]:+,.2f}円'
            else:
                text += "　除外後の比較不足"
            rows.append(text)
            for i in comparison["reversed_without"] or []:
                rows.append(f"      第{i}期の除外で符号反転")
        if item["reversed_total"]:
            rows.append("      売買費用の変更で通算差の符号反転")
    return rows
