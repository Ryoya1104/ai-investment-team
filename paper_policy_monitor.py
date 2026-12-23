"""2つの固定計画と夜間記録を点検し、両方の採点後だけ判断週別の検算結果を表示する。"""
import argparse
from copy import copy
from datetime import date, datetime
import json
from pathlib import Path

import paper_policy_health as health
import paper_policy_impacts as impacts
import paper_policy_protocol as protocol
from swing.forward import JST
from team_session import Pending


STAGES = {"waiting": "日次記録待ち", "awaiting_score": "元の採点待ち",
          "awaiting_scenario_score": "追加採点待ち", "scored": "両採点を再現済み"}
ISSUES = {"overdue": "未確定のまま期限超過", "expired": "期限後確定",
          "missing_answers": "回答不足", "audit_issues": "照合票不備"}


def weekly(state):
    weeks = {}
    for day, run in state["runs"].items():
        year, number, _ = date.fromisoformat(day).isocalendar()
        row = weeks.setdefault(f"{year}-W{number:02d}", dict(
            checked=0, recovered=0, missing=0, unconfirmed=0, waiting=0))
        pending = state["waiting"] and day == state["waiting"]["day"]
        key = run["state"]
        if pending and key in ("missing", "unconfirmed"):
            key = "waiting"
        row[key] += 1
    return weeks


def inspect(args, now):
    check = copy(args)
    check.action, check.runs = "check", True
    registration = protocol.run(check, now)
    state = health.inspect(check, now)
    if any(state[k] != registration[k] for k in ("first", "last", "required", "recorded")):
        raise ValueError("点検中に記録が変わりました")
    stage = registration["status"]
    data = dict(attention=state["status"] == "attention", health=state, weeks=weekly(state))
    if stage == "ready":
        path = args.out/"scenario-score"/(state["last"]+".json")
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError("追加採点の保存先を確認してください")
        if not path.is_file():
            stage = "awaiting_scenario_score"
        else:
            data["analysis"] = impacts.review(check, now)
            if (health.inspect(check, now) != state or
                    set(data["weeks"]) != set(data["analysis"]["policies"]["value"]["effect"]["lead"]["weeks"])):
                raise ValueError("検算中に夜間記録が変わりました")
            stage = "scored"
    return dict(data, stage=stage, model_calls=0)


def render(data):
    state = data["health"]
    flag = "要確認" if data["attention"] else "点検済み"
    lines = [f'{state["first"]} ～ {state["last"]}　{state["recorded"]}/{state["required"]}日確定'
             f'　{STAGES[data["stage"]]}　{flag}']
    if state["waiting"]:
        lines.append(f'確定待ち {state["waiting"]["day"]}　期限 {state["waiting"]["deadline"]}')
    for key, name in ISSUES.items():
        if state[key]:
            lines.append(name + "　" + "、".join(state[key]))
    for day, run in state["runs"].items():
        if run["state"] in ("missing", "unconfirmed") and not (
                state["waiting"] and day == state["waiting"]["day"]):
            lines.append(day + ("　起動なし" if run["state"] == "missing" else "　起動と選考の対応未確認"))
    analysis = data.get("analysis")
    if analysis:
        lines.append(f'研究用の判断週別内訳　片道{analysis["fee_bps"]}bp　期間AI費は通算で控除')
    for week, run in data["weeks"].items():
        lines.append(f'{week}　夜間照合{run["checked"]}　復旧{run["recovered"]}　起動なし{run["missing"]}'
                     f'　未確認{run["unconfirmed"]}　待機{run["waiting"]}')
        if analysis:
            group = analysis["policies"]["value"]
            row = group["effect"]["lead"]["weeks"][week]
            ai = group["filtered"]["single"]["weeks"][week]
            lines.append(f'  売買代金・3役の見送り差 {row["net"]:+,.2f}円'
                         f'（直接 {row["direct"]["net"]:+,.2f}、代替 {row["replacement"]["net"]:+,.2f}、'
                         f'後続 {row["later"]["net"]:+,.2f}）')
            lines.append(f'  見送り後の3役−分析単独 {ai["net"]:+,.2f}円'
                         f'（追加損失 {ai["added_loss"]:+,.2f}、回避損失 {ai["avoided_loss"]:+,.2f}、'
                         f'見送り利益 {ai["missed_profit"]:+,.2f}、追加利益 {ai["added_profit"]:+,.2f}、'
                         f'未決済差 {ai["open_delta"]:+,.2f}）')
            if ai["unfilled"] or ai["gap_cancelled"] or ai["pending"]:
                lines.append(f'  未成立 {ai["unfilled"]}　寄り付き取消 {ai["gap_cancelled"]}　'
                             f'判定待ち {ai["pending"]}（共通注文は重複除外）')
    if analysis:
        def note(row):
            reasons = []
            if data["attention"]:
                reasons.append("記録要確認")
            if row.get("status") == "no_fills":
                reasons.append("無約定あり")
            elif row.get("status") == "identical_fills":
                reasons.append("同一約定")
            if analysis["incomplete_coverage"]:
                reasons.append("期限超過・回答不足あり")
            if not row["comparable"] and not reasons:
                reasons.append("約定差なし")
            return "　比較保留（" + "、".join(reasons) + "）" if reasons else ""

        primary = analysis["policies"]["value"]["effect"]["lead"]
        lines.append(f'追加研究の主比較　見送り後−元 {primary["delta"]:+,.2f}円{note(primary)}')
        for policy, name in (("value", "売買代金"), ("switch", "相場切替")):
            for arm, other in (("single", "分析単独"), ("rule", "AIなし")):
                pair = analysis["policies"][policy]["filtered"][arm]
                lines.append(f'{name}・見送り後の3役−{other}　期間AI費差 {pair["extra_ai_yen"]:+,.2f}円'
                             f'　控除後 {pair["net_yen"]:+,.2f}円{note(pair)}')
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path, required=True)
    for key in ("start", "sha", "receipt"):
        parser.add_argument("--"+key, required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        data = inspect(args, datetime.now(JST))
        print(json.dumps(data, allow_nan=False, ensure_ascii=False) if args.json else render(data))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError,
            AttributeError, Pending, RuntimeError):
        parser.error("計画の指紋・版・帳簿・起動履歴・採点結果を確認してください")
    return int(data["attention"])


if __name__ == "__main__":
    raise SystemExit(main())
