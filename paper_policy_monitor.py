"""2つの固定計画と夜間記録を点検し、両方の採点後だけ判断週別の検算結果を表示する。"""
import argparse
from copy import copy
from datetime import date, datetime
import json
from pathlib import Path

import paper_book as book
import paper_policy_health as health
import paper_policy_impacts as impacts
import paper_policy_protocol as protocol
from paper_weekly import same
from swing.forward import JST
from team_session import Pending


STAGES = {"waiting": "日次記録待ち", "awaiting_score": "元の採点待ち",
          "awaiting_scenario_score": "追加採点待ち", "scored": "両採点を再現済み"}
ISSUES = {"overdue": "未確定のまま期限超過", "expired": "期限後確定",
          "missing_answers": "回答不足", "audit_issues": "照合票不備"}


def run_days(state):
    for day, run in state["runs"].items():
        year, number, _ = date.fromisoformat(day).isocalendar()
        key = run["state"]
        if state["waiting"] and day == state["waiting"]["day"] and key in ("missing", "unconfirmed"):
            key = "waiting"
        yield f"{year}-W{number:02d}", day, key, run


def weekly(state):
    weeks = {}
    for week, _, key, _ in run_days(state):
        row = weeks.setdefault(week, dict(checked=0, recovered=0, missing=0, unconfirmed=0, waiting=0))
        row[key] += 1
    return weeks


def incidents(state):
    weeks = {}
    for week, day, key, run in run_days(state):
        issues = [k for k in ISSUES if day in state[k]]
        if key in ("checked", "waiting") and not (issues or run["incomplete"] or run["errors"]):
            continue
        weeks.setdefault(week, {})[day] = dict(run, state=key, issues=issues)
    return weeks


def incident_lines(events):
    labels = dict(checked="夜間照合", recovered="夜間復旧", missing="起動なし",
                  unconfirmed="対応未確認", waiting="待機中")
    lines = []
    for day, event in events.items():
        parts = [day, labels[event["state"]]]
        if event["incomplete"]:
            parts.append(f'未完了{event["incomplete"]}回')
        if event["errors"]:
            parts.append(f'取得エラー{event["errors"]}回')
        parts.extend(ISSUES[k] for k in event["issues"])
        lines.append("    " + "　".join(parts))
    return lines


ANSWER_LABELS = {"both_occupied": "分析単独・3役とも保有枠使用中",
                 "not_started": "依頼開始記録なし", "started": "依頼開始後に回答未確定"}


def answer_context(args, state):
    """回答不足を解消扱いにせず、記録時の仮口座と開始回数だけを確認する。"""
    missing = set(state["missing_answers"])
    if not missing:
        return {}
    rows = book.history(args.home, args.start)
    details = {}
    for row in rows:
        day = row["date"]
        if day not in missing:
            continue
        if row["trial"] or not row["firms"]:
            raise ValueError("回答の記録が変わりました")
        single = row["alternatives"]["single"]["account"]
        if row["calls"]:
            reason = "started"
        elif row["account"]["active"] and single["active"]:
            reason = "both_occupied"
        else:
            reason = "not_started"
        details[day] = dict(reason=reason, calls=row["calls"])
    if set(details) != missing:
        raise ValueError("回答不足の日付が一致しません")
    return details


def ai_pairs(analysis):
    for policy, name in (("value", "売買代金"), ("switch", "相場切替")):
        for arm, other in (("single", "分析単独"), ("rule", "AIなし")):
            yield f"{name}・見送り後の3役−{other}", analysis["policies"][policy]["filtered"][arm]


def check_ai_weeks(analysis, weeks):
    for _, pair in ai_pairs(analysis):
        if pair["weeks"].keys() != weeks.keys():
            raise ValueError("AI比較と夜間記録の判断週が異なります")
        same(sum(row["net"] for row in pair["weeks"].values()), pair["trading_yen"])
        same(pair["trading_yen"] - pair["extra_ai_yen"], pair["net_yen"])


def ai_week_line(label, row):
    line = f'  {label} {row["net"]:+,.2f}円'
    if not row["lead_only"] and not row["control_only"]:
        line += f'　共通仮注文のみ{row["common"]}件' if row["common"] else "　仮注文なし"
    else:
        line += (f'　3役のみ{row["lead_only"]}件・対照のみ{row["control_only"]}件・共通{row["common"]}件'
                 f'（追加損失 {row["added_loss"]:+,.2f}、回避損失 {row["avoided_loss"]:+,.2f}、'
                 f'見送り利益 {row["missed_profit"]:+,.2f}、追加利益 {row["added_profit"]:+,.2f}、'
                 f'未決済差 {row["open_delta"]:+,.2f}）')
    if row["unfilled"] or row["gap_cancelled"] or row["pending"]:
        line += (f'　未成立 {row["unfilled"]}　寄り付き取消 {row["gap_cancelled"]}　'
                 f'判定待ち {row["pending"]}（共通注文は重複除外）')
    return line


def inspect(args, now):
    check = copy(args)
    check.action, check.runs = "check", True
    registration = protocol.run(check, now)
    state = health.inspect(check, now)
    if any(state[k] != registration[k] for k in ("first", "last", "required", "recorded")):
        raise ValueError("点検中に記録が変わりました")
    stage = registration["status"]
    # 期限前でも終了済みの取得エラーは通知対象。起動待ちや処理中だけでは警告しない。
    unresolved = [day for day, run in state["runs"].items()
                  if run["state"] == "unconfirmed" and run["errors"]]
    data = dict(attention=state["status"] == "attention" or bool(unresolved),
                unresolved_errors=unresolved, answer_context=answer_context(args, state),
                health=state, weeks=weekly(state),
                incidents=incidents(state))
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
            check_ai_weeks(data["analysis"], data["weeks"])
            stage = "scored"
    return dict(data, stage=stage, model_calls=0)


def render(data):
    state = data["health"]
    flag = "要確認" if data["attention"] else "点検済み"
    lines = [f'{state["first"]} ～ {state["last"]}　{state["recorded"]}/{state["required"]}日確定'
             f'　{STAGES[data["stage"]]}　{flag}']
    if state["waiting"]:
        lines.append(f'確定待ち {state["waiting"]["day"]}　期限 {state["waiting"]["deadline"]}')
    if data["unresolved_errors"]:
        lines.append("取得エラー未復旧　" + "、".join(data["unresolved_errors"]))
    for day, row in data["answer_context"].items():
        lines.append(f'{day}　回答不足の内訳　{ANSWER_LABELS[row["reason"]]}　開始{row["calls"]}回')
    analysis = data.get("analysis")
    if analysis:
        lines.append(f'研究用の判断週別内訳　片道{analysis["fee_bps"]}bp　期間AI費は通算で控除')
    for week, run in data["weeks"].items():
        lines.append(f'{week}　夜間照合{run["checked"]}　復旧{run["recovered"]}　起動なし{run["missing"]}'
                     f'　未確認{run["unconfirmed"]}　待機{run["waiting"]}')
        lines.extend(incident_lines(data["incidents"].get(week, {})))
        if analysis:
            group = analysis["policies"]["value"]
            row = group["effect"]["lead"]["weeks"][week]
            lines.append(f'  売買代金・3役の見送り差 {row["net"]:+,.2f}円'
                         f'（直接 {row["direct"]["net"]:+,.2f}、代替 {row["replacement"]["net"]:+,.2f}、'
                         f'後続 {row["later"]["net"]:+,.2f}）')
            lines.extend(ai_week_line(label, pair["weeks"][week]) for label, pair in ai_pairs(analysis))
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
        for label, pair in ai_pairs(analysis):
            lines.append(f'{label}　期間AI費差 {pair["extra_ai_yen"]:+,.2f}円'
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
