"""次期の方式固定後、分析と統括の一致条件を追加の研究として先に記録する。"""
import argparse
from copy import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path

import paper_book as book
import paper_policy_protocol as protocol
from swing.forward import JST, digest
from swing.record_store import save_once
from team_forward import stamp
from team_inputs import private_folder
from team_session import Pending


def plan(choice, seal, sealed):
    if not stamp(choice["sealed_at"]) <= sealed < book.moment(choice["date"], 9):
        raise ValueError("方式を固定した後、評価初日の寄り付き前に登録してください")
    # 日次処理・採点・方式の版は、元の3つの計画で別に照合する。
    modules = ("agreement", "ai", "impacts", "weeks", "evaluation", "series")
    root = Path(__file__).parent
    code = {name: digest((root/f"paper_policy_{name}.py").read_text(encoding="utf8")) for name in modules}
    return dict(date=choice["date"], last=choice["last"], sealed_at=sealed.isoformat(),
                choice_sha=seal.lower(), policy=choice["choice"]["policy"], code=code,
                condition="filtered_single_and_lead_in_original_order",
                primary="agreement_minus_selected_lead_at_fee_bps",
                metric="net_marked_yen_after_same_lead_ai", research_only=True, model_calls=0)


def paths(out, first):
    root = private_folder(out)
    folder = root/"agreement-plan"
    if folder.is_symlink() or folder.resolve() != folder:
        raise ValueError("一致条件の保存先を確認してください")
    return root/"holdout-plan"/(first+".json"), folder/(first+".json")


def lock(args, clock):
    import paper_policy_holdout as holdout

    check = copy(args)
    check.action = "check"
    start = holdout.local_time(clock)
    state = holdout.run(check, lambda: start)
    out = Path(args.study[-1][0])
    source, path = paths(out, state["first"])
    if (state["status"] != "waiting" or state["recorded"] or any(path.parent.glob("*.json"))
            or any((out/"score").glob("*.json")) or any((out/"scenario-score").glob("*.json"))):
        raise ValueError("開始済みの期間・登録済みの一致条件は変更できません")
    choice = protocol.checked(source, args.seal)
    sealed = holdout.local_time(clock)
    if sealed < start:
        raise ValueError("登録中に時刻が戻りました")
    data = plan(choice, args.seal, sealed)
    saved = save_once(path.parent, state["first"], data, indent=2)
    return dict(status="locked", first=data["date"], last=data["last"], research_only=True,
                agreement_seal=hashlib.sha256(saved.read_bytes()).hexdigest())


def verify(studies, plans, seals, fingerprints, now):
    # 方式の検証に成功した全評価期が対象。一部の好成績だけを選べないようにする。
    if len(fingerprints) != len(seals) or len(set(fingerprints)) != len(seals):
        raise ValueError("全評価期の一致条件の指紋が必要です")
    for study, scenario, seal, fingerprint in zip(studies[1:], plans[1:], seals, fingerprints, strict=True):
        source, path = paths(study.out, scenario["days"][0])
        if list(path.parent.glob("*.json")) != [path]:
            raise ValueError("一致条件の登録を確認してください")
        saved = protocol.checked(path, fingerprint)
        choice = protocol.checked(source, seal)
        sealed = stamp(saved["sealed_at"])
        if sealed > now or digest(saved) != digest(plan(choice, seal, sealed)):
            raise ValueError("一致条件・方式・実装の版が異なります")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "home"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--study", action="append", nargs=3, metavar=("OUT", "SHA", "RECEIPT"), required=True)
    parser.add_argument("--seal", required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(lock(args, lambda: datetime.now(JST)), allow_nan=False))
    except (ValueError, TypeError, OSError, KeyError, IndexError, AttributeError, RuntimeError,
            OverflowError, Pending):
        parser.error("登録時刻と両期の計画・方式の指紋を確認してください")


if __name__ == "__main__":
    main()
