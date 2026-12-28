"""事前固定した選択だけを連続した評価期間で検算する。"""
from team_forward import stamp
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


def summarize(results, periods):
    report = transfer.walk(results)
    report["stage"] = "precommitted"
    for item, period in zip(report["tests"], periods[1:], strict=True):
        item.update(first=period["first"], last=period["last"], source=period["source"])
    report["worst_period_drawdown_pct"] = max(row["drawdown_pct"] for row in report["tests"])
    return report


def lines(report):
    rows = transfer.lines(report)
    rows[0] = "事前固定した方式の評価（決算見送り後・3役、第1期を除外）"
    rows.append(f'  各評価期の最大下落率のうち最も大きい値 {report["worst_period_drawdown_pct"]:.3f}%')
    return rows
