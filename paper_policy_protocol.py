"""20日研究と同じ未知期間で、決算見送りと仮費用の組合せを別に事前固定する。"""
import argparse
from copy import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path

from earnings_study import read
import paper_book as book
import paper_policy_forward as forward
import paper_policy_scenarios as scenarios
from swing.dividends import unique
from swing.forward import JST, digest
from swing.jquants import business_days
from swing.record_store import save_once
from team_forward import stamp
from team_inputs import private_folder
from team_session import Pending


def sources():
    names = ("protocol", "scenarios", "calendar", "cost", "stress", "attribution")
    root = Path(__file__).parent
    return {name: digest((root/f"paper_policy_{name}.py").read_text(encoding="utf8")) for name in names}


def plan(args, parent, sealed, costs):
    scenarios.validate(**costs)
    if not stamp(parent["sealed_at"]) <= sealed < book.moment(parent["days"][0], 9):
        raise ValueError("元の固定後から初日の寄り付き前までに登録してください")
    calendar = read(args.home/"calendar"/(parent["date"]+".json"))
    if calendar.pop("checksum") != parent["calendar"] or digest(calendar) != parent["calendar"]:
        raise ValueError("元の営業日表と一致しません")
    horizon = book.RULES["days"]
    days = business_days(calendar["sessions"])[1:]
    if len(days) < len(parent["days"])+horizon:
        raise ValueError("最終日の保有期限までの営業日表が必要です")
    return dict(date=parent["date"], stage="scenario_plan", parent_sha=args.sha.lower(),
                sealed_at=sealed.isoformat(), days=parent["days"], horizon=horizon,
                costs=costs, code=sources(), primary="value_lead_filtered_minus_original_at_fee_bps",
                metric="net_marked_yen_after_period_ai", secondary="other_accounts_and_base_rate",
                research_only=True, model_calls=0)


def checked(path, sha):
    if path.is_symlink():
        raise ValueError("リンクされた計画は使用できません")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha.lower():
        raise ValueError("固定時の指紋と一致しません")
    return json.loads(raw, object_pairs_hook=unique)


def run(args, now):
    check = copy(args)
    check.action = "check"
    state = forward.run(check, now)
    now = now.astimezone(JST)
    folder = private_folder(args.out)
    parent_path, = (folder/"plan").glob("*.json")
    parent = checked(parent_path, args.sha)
    plans, scores = folder/"scenario-plan", folder/"scenario-score"
    for target in (plans, scores):
        if target.is_symlink() or target.resolve() != target:
            raise ValueError("追加研究の保存先を研究フォルダ内にしてください")
    path, result = plans/parent_path.name, scores/(state["last"]+".json")
    if args.action == "lock":
        if (state["recorded"] or any((folder/"score").glob("*.json"))
                or any(plans.glob("*.json")) or any(scores.glob("*.json"))):
            raise ValueError("途中の登録や再固定はできません")
        costs = dict(fee_bps=args.fee_bps, single_yen=args.single_yen, lead_yen=args.lead_yen)
        data = plan(args, parent, now, costs)
        saved = save_once(plans, data["date"], data, indent=2)
        return dict(status="locked", first=state["first"], last=state["last"],
                    receipt=hashlib.sha256(saved.read_bytes()).hexdigest())
    if list(plans.glob("*.json")) != [path] or any(p != result for p in scores.glob("*.json")):
        raise ValueError("追加研究の期間を確認してください")
    data = checked(path, args.receipt)
    sealed = stamp(data["sealed_at"])
    if sealed > now or digest(data) != digest(plan(args, parent, sealed, data["costs"])):
        raise ValueError("追加研究の条件・コードが変わりました")
    if state["status"] == "ready" and not (folder/"score"/result.name).is_file():
        state["status"] = "awaiting_score"
    if args.action == "check":
        return state
    if args.action not in ("score", "verify") or state["status"] != "ready" or result.is_symlink():
        raise ValueError("元の20日分の採点と保存先を確認してください")
    study = copy(args)
    study.demo = False
    vars(study).update(data["costs"])
    report = scenarios.run(study, now)
    primary = report["rates"][str(study.fee_bps)]["effect"]["value"]["lead"]
    if checked(path, args.receipt) != data or sources() != data["code"]:
        raise ValueError("採点中に追加計画かコードが変わりました")
    output = dict(stage="completed_scenario", date=state["last"], receipt=args.receipt.lower(),
                  parent_sha=args.sha.lower(), primary=primary, report=report)
    if args.action == "verify":
        if digest(read(result)) != digest(output):
            raise ValueError("追加研究の採点結果を再現できません")
        return output
    save_once(scores, state["last"], output, indent=2)
    return dict(status="scored", primary=primary, incomplete_coverage=report["incomplete_coverage"],
                result_sha=digest(output))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("lock", "check", "score"):
        sub = actions.add_parser(name)
        for key in ("root", "home", "out"):
            sub.add_argument("--"+key, type=Path, required=True)
        sub.add_argument("--start", required=True)
        sub.add_argument("--sha", required=True)
        if name == "lock":
            scenarios.arguments(sub)
        else:
            sub.add_argument("--receipt", required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run(args, datetime.now(JST)), allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, Pending, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
