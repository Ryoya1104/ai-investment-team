"""直前期の両採点だけで次期の方式を別途固定し、次期の両採点後に照合する。"""
import argparse
from copy import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path

import paper_book as book
import paper_policy_health as health
import paper_policy_protocol as protocol
import paper_policy_transfer as transfer
from paper_policy_series import validate
from swing.forward import JST, digest
from swing.record_store import save_once
from team_forward import stamp
from team_inputs import private_folder
from team_session import Pending


def plan(plans, previous, sealed):
    prior, target = plans
    first = target["days"][0]
    if not stamp(target["sealed_at"]) <= sealed < book.moment(first, 9):
        raise ValueError("次期の追加計画固定後、初日の寄り付き前に登録してください")
    code = {p.name: digest(p.read_text(encoding="utf8"))
            for p in (Path(__file__), Path(transfer.__file__), Path(health.__file__))}
    return dict(date=first, last=target["days"][-1], sealed_at=sealed.isoformat(),
                plans=[digest(prior), digest(target)], previous=digest(previous), code=code,
                choice=transfer.choose(previous), condition="filtered_lead_at_specified_fee",
                primary="chosen_minus_value", secondary="chosen_minus_switch", research_only=True)


def verify_period(item, now):
    state = health.inspect(item, now)
    if state["status"] != "ready":
        raise ValueError("夜間記録、期限、回答を確認してください")
    check = copy(item)
    check.action = "verify"
    result = protocol.run(check, now)
    if health.inspect(item, now) != state:
        raise ValueError("検証中に記録が変わりました")
    return result


def local_time(clock):
    value = clock()
    if value.tzinfo is None:
        raise ValueError("時刻にはタイムゾーンが必要です")
    return value.astimezone(JST)


def run(args, clock):
    now = local_time(clock)
    if len(args.study) != 2:
        raise ValueError("直前期と評価期の2期間を順に指定してください")
    studies, plans, states = [], [], []
    for folder, sha, receipt in args.study:
        item = copy(args)
        item.out, item.sha, item.receipt = Path(folder), sha, receipt
        item.action, item.runs = "check", True
        states.append(protocol.run(item, now))
        path, = (item.out/"scenario-plan").glob("*.json")
        plans.append(protocol.checked(path, receipt))
        studies.append(item)
    validate(plans)
    target = studies[1]
    folder = private_folder(target.out)/"holdout-plan"
    if folder.is_symlink() or folder.resolve() != folder:
        raise ValueError("方式選択の保存先を確認してください")
    state = states[1]
    path = folder/(state["first"]+".json")
    if state["status"] == "ready" and not (target.out/"scenario-score"/(state["last"]+".json")).is_file():
        state["status"] = "awaiting_scenario_score"
    if args.action == "lock":
        if (args.seal or state["recorded"] or any(folder.glob("*.json"))
                or any((target.out/"score").glob("*.json")) or any((target.out/"scenario-score").glob("*.json"))):
            raise ValueError("途中の登録・再固定はできません")
        previous = verify_period(studies[0], now)
        # 直前期の再生中に期限を越えた場合にも固定しない。
        sealed = local_time(clock)
        if sealed < now:
            raise ValueError("時刻が戻りました")
        data = plan(plans, previous, sealed)
        saved = save_once(folder, data["date"], data, indent=2)
        return dict(status="locked", first=data["date"], last=data["last"], policy=data["choice"]["policy"],
                    seal=hashlib.sha256(saved.read_bytes()).hexdigest())
    if not args.seal or list(folder.glob("*.json")) != [path]:
        raise ValueError("方式選択の計画と固定時の指紋が必要です")
    saved = protocol.checked(path, args.seal)
    sealed = stamp(saved["sealed_at"])
    previous = verify_period(studies[0], now)
    if sealed > now or digest(saved) != digest(plan(plans, previous, sealed)):
        raise ValueError("固定した選択条件と一致しません")
    if args.action == "check":
        return dict(state, policy=saved["choice"]["policy"])
    if args.action != "verify" or state["status"] != "ready":
        raise ValueError("評価期の両採点後に照合してください")
    current = verify_period(target, now)
    result = transfer.evaluate(saved["choice"], current)
    comparable = {p: result["policy"] != p and result["status"] == "compared"
                  for p in ("value", "switch")}
    if protocol.checked(path, args.seal) != saved:
        raise ValueError("検証中に選択記録が変わりました")
    return dict(status="verified", first=saved["date"], last=saved["last"], source=digest(current),
                result=result, comparable=comparable, model_calls=0, research_only=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("lock", "check", "verify"))
    for key in ("root", "home"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--study", action="append", nargs=3, metavar=("OUT", "SHA", "RECEIPT"), required=True)
    parser.add_argument("--seal")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run(args, lambda: datetime.now(JST)), allow_nan=False))
    except (ValueError, TypeError, OSError, KeyError, IndexError, AttributeError, RuntimeError,
            OverflowError, Pending):
        parser.error("両期の指紋・夜間記録・採点・方式の登録時刻を確認してください")


if __name__ == "__main__":
    main()
