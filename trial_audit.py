"""登録済みのチャート試験を点検する。取得、採点、ファイルの変更は行わない。"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, time, timedelta
from pathlib import Path

from forward_intake import append_sessions, load_trial, stored_sessions
from swing.backtest import BENCHMARK_CODE
from swing.compare import WIDTH, portfolios
from swing.dividends import unique
from swing.forward import JST, digest, fingerprints
from swing.loss_study import market_gate
from trial_feed import checked


MESSAGES = {
    "before_start": "対象となる引け後の営業日はまだありません。",
    "checking": "実行中の記録があります。完了後に点検してください。",
    "waiting": "初回の取得を待っています。",
    "retry_pending": "当日の再試行またはその実行記録を待っています。",
    "missing": "日足が不足しています。PCの稼働とRSSの接続を確認してください。",
    "unconfirmed": "日足はありますが完了記録が一致しません。実行記録を確認してください。",
    "unscored": "最終日までの日足がそろい、採点記録がありません。最終処理を確認してください。",
    "ready": "直近の対象日に候補があります。",
    "no_candidates": "直近の対象日は候補ゼロです。",
    "invalid": "登録内容または記録に不整合があります。上書きせず照合してください。",
}
ISSUES = {"missing", "unconfirmed", "unscored", "invalid"}


def read_attempt(path, day, now, expected):
    log = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    started = datetime.fromisoformat(log["started"])
    if started.tzinfo is None or started > now:
        raise ValueError("記録時刻が不正です")
    local = started.astimezone(JST)
    if (local.date().isoformat() != day or local.strftime("%Y-%m-%d_%H%M%S_%f") != path.stem
            or local.time() < time(15, 30) or type(log["completed"]) is not bool):
        raise ValueError("対象日の実行記録が不正です")
    if log["completed"]:
        if "error" in log or digest(log["result"]) != digest(expected):
            raise ValueError("当日の完了記録と必要日数が一致しません")
        return local, "complete"
    if "error" in log:
        return local, "failed"
    if "result" in log:
        return local, "incomplete"
    return local, "running" if now - started < timedelta(minutes=15) else "stalled"


def latest_attempt(root, day, now, expected):
    files = sorted((root / "logs").glob(day + "_*.json"))
    if not files:
        return None, "absent"
    try:
        return read_attempt(files[-1], day, now, expected)
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return None, "invalid"


def pending_status(now, started):
    """当日分が未保存で、実行中の記録がない場合の待機状態。"""
    for hour, status in ((16, "waiting"), (20, "retry_pending")):
        if now.time() < time(hour, 45) and (started is None or started.time() < time(hour, 30)):
            return status
    return "missing"


def verify_score(root, plan, days, due, market, missing):
    files = list((root / "scores").glob("*.json"))
    if not files:
        return False
    if missing or due != days or len(files) != 1 or files[0].stem != days[-1]:
        raise ValueError("日足の揃う前の採点または対象外の日付です")
    score = json.loads(files[0].read_text(encoding="utf-8"))
    hashes = fingerprints(market, days[-1])
    if (score["date"] != days[-1] or score["start"] != days[0] or score["protocol"] != digest(plan)
            or score["inputs"] != {d: hashes[d] for d in days}
            or not isinstance(score["report"], str) or not score["report"].strip()):
        raise ValueError("採点記録の入力が試験と一致しません")
    return True


def inspect(root, plan_sha, calendar_sha, now):
    now = now.astimezone(JST)
    paths = list((root / "protocol").glob("*.json"))
    if len(paths) != 1:
        raise ValueError("登録済みの計画が1件必要です")
    plan = checked(paths[0], plan_sha)
    calendar = checked(root / "calendar.json", calendar_sha)
    path, market, days, due = load_trial(root, calendar, now)
    # 別フォルダから点検しても、登録先に置いた計算コードの差異を見落とさない。
    if (root / "swing").exists() or (root / "trial_schedule.py").exists():
        source = {p.name: hashlib.sha256(p.read_text(encoding="utf-8").encode()).hexdigest()
                  for p in (root / "swing").glob("*.py")}
        if source != plan["source"]:
            raise ValueError("配置した計算コードと登録内容が違います")
    _, saved = stored_sessions(root, path, days, due, set(market))
    missing = [d for d in due if d not in saved]
    if not missing:
        append_sessions(market, due, saved)
    scored = verify_score(root, plan, days, due, market, missing)
    progress = dict(expected=len(due), saved=len(saved), missing=missing, end=days[-1], scored=scored)
    day = due[-1] if due else None
    result = dict(**progress, day=day, first=days[0], symbols=len(market), candidates=None, attempt=None)
    if not day:
        return dict(result, status="before_start")
    started, attempt = latest_attempt(root, day, now, progress)
    result["attempt"] = attempt
    if attempt == "running":
        return dict(result, status="checking")
    if missing:
        if attempt in ("complete", "invalid"):
            return dict(result, status="invalid")
        if missing == [now.date().isoformat()]:
            return dict(result, status=pending_status(now, started))
        return dict(result, status="missing")
    if due == days and not scored:
        return dict(result, status="unscored")
    if attempt != "complete":
        return dict(result, status="unconfirmed")
    records = market_gate(market[BENCHMARK_CODE], portfolios(market, due)[WIDTH])
    result["candidates"] = len(records[-1].picks)
    return dict(result, status="ready" if result["candidates"] else "no_candidates")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plan-sha", required=True)
    parser.add_argument("--calendar-sha", required=True)
    args = parser.parse_args(argv)
    try:
        report = inspect(args.root, args.plan_sha, args.calendar_sha, datetime.now(JST))
    except (ValueError, OSError, TypeError, KeyError, OverflowError) as exc:
        report = dict(status="invalid", error=str(exc))
    status = report["status"]
    print(json.dumps(dict(report, message=MESSAGES[status]), ensure_ascii=False))
    return int(status in ISSUES)


if __name__ == "__main__":
    raise SystemExit(main())
