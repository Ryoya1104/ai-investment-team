"""採点済みの週次研究を照合し、期間AI費の影響を標準出力に表示する。保存なし。"""
from __future__ import annotations

import argparse
import json
from copy import copy
from datetime import datetime
from pathlib import Path

from earnings_study import read
from forward_intake import load_trial, stored_sessions
from swing.forward import JST, SESSIONS, digest
from trial_audit import verify_score
from trial_feed import checked
from weekly_ai_cost import finite
import weekly_ai_paths
import weekly_forward
from weekly_review import history


def run(args, now):
    if finite(args.ai_yen) < 0:
        raise ValueError("仮の期間AI費は0円以上で指定してください")

    # 既存の固定時刻・資料・コードの検査を通す。lock と score は呼ばない。
    check = copy(args)
    check.action = "check"
    state = weekly_forward.run(check, now)
    if state["status"] != "checked" or state["matched"] != SESSIONS:
        raise ValueError("本試験の全営業日が必要です")
    folder = weekly_forward.destination(args, "results")
    path = folder / (state["last"] + ".json")
    if list(folder.glob("*.json")) != [path]:
        raise ValueError("週次研究の採点済み結果が1件必要です")
    source = read(path)
    lock_sha = args.lock_sha.lower()
    if source["stage"] != "completed_research" or source["lock_sha"] != lock_sha:
        raise ValueError("週次研究の結果と固定時の SHA-256 が一致しません")

    # 再生に使う資料も固定時の内容に一致させる。検査後のファイル変更を見逃さない。
    calendar = checked(args.trial / "calendar.json", args.calendar_sha)
    protocol, market, days, due = load_trial(args.trial, calendar, now)
    original = checked(protocol, args.plan_sha)
    _, saved = stored_sessions(args.trial, protocol, days, due, set(market))
    if due != days or set(saved) != set(days):
        raise ValueError("本試験の全営業日が必要です")
    study = history(args.history)
    plan, groups = weekly_forward.plan_for(args, original, market, study, days)
    lock = weekly_forward.destination(args, "lock") / (plan["date"] + ".json")
    sealed = checked(lock, lock_sha)
    sealed.pop("sealed_at")
    if digest(sealed) != digest(plan):
        raise ValueError("固定した週次研究の資料が変わりました")
    data, records, stamp = weekly_forward.candidate_check(market, study, days, saved)
    if not verify_score(args.trial, original, days, due, market, []):
        raise ValueError("本試験の採点記録が必要です")

    reproduced = weekly_forward.evaluate(plan, groups, data, records, stamp, lock_sha)
    if digest(reproduced) != digest(source):
        raise ValueError("週次研究の保存結果と再計算が一致しません")
    report = weekly_ai_paths.study(data, days, records, plan["menu"], source, args.ai_yen, lock_sha)
    return dict(report, lock_sha=lock_sha, primary=source["primary"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("trial", "history", "ideas", "sectors", "source", "out"):
        parser.add_argument("--" + name, type=Path, required=True,
                            help="既存の週次研究フォルダ（読み取り専用）" if name == "out" else None)
    for name in ("plan-sha", "calendar-sha", "lock-sha"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--ai-yen", type=float, required=True)
    args = parser.parse_args(argv)
    try:
        result = run(args, datetime.now(JST))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
