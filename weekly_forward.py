"""本試験のデータを読むだけの週次研究。開始前の固定と、本試験完了後の比較を分ける。"""
from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import asdict
from datetime import datetime, time
from pathlib import Path

import sector_study
import weekly_hypotheses
import weekly_replay
from forward_intake import append_sessions, load_trial, stored_sessions
from swing.backtest import BENCHMARK_CODE
from swing.bars import readjust
from swing.compare import WIDTH, portfolios
from swing.forward import COSTS, JST, PATHS, digest, fingerprints
from swing.loss_study import market_gate
from swing.record_store import save_once
from swing.screen import ScreenParams
from trial_audit import verify_score
from trial_feed import checked
from weekly_review import history, prepare
from weekly_trials import SEED


def scripts():
    # swing/ は本試験の protocol と別途照合する。改行コードは正規化する。
    names = ("weekly_forward", "weekly_replay", "weekly_hypotheses", "weekly_trials", "weekly_review",
             "sector_study", "candidate_order", "dividend_replay", "model_calls", "earnings_study",
             "trial_feed", "trial_audit", "forward_intake")
    return {n: digest(Path(__file__).with_name(n + ".py").read_text(encoding="utf-8")) for n in names}


def match_history(before, after, cutoff):
    if before.keys() != after.keys():
        raise ValueError("元の試験と研究用履歴の対象が違います")
    params = ScreenParams()
    window = max(params.volume_days, params.value_days)
    for c in before:
        a, b = readjust(before[c]), readjust(after[c])
        if (not b or b[-1].date != cutoff or len(a) != len(b) or a[-window:] != b[-window:]
                or any((x.date, x.ao, x.ah, x.al, x.ac) != (y.date, y.ao, y.ah, y.al, y.ac)
                       for x, y in zip(a, b))):
            raise ValueError("調整済み四本値か直近の取引単位が異なります")
    return digest(fingerprints(after, cutoff))


def plan_for(args, plan, market, study, days):
    report = weekly_hypotheses.check(args.ideas)
    mapping = sector_study.load_map(args.sectors, args.source)
    groups = sector_study.sectors(mapping, days[0], market)
    stamp = match_history(market, study, plan["date"])
    plan = dict(date=plan["date"], stage="independent_research", trial=digest(plan),
                calendar=args.calendar_sha.lower(), days=days, history=stamp, scripts=scripts(),
                model=report["model"], model_calls=0, reused=report["valid"], proposals=digest(report),
                menu=weekly_replay.actions(report), mapping=digest(mapping),
                primary="selected_vs_mechanical", secondary="peer_rank_vs_base_and_random",
                metric="median_paired_net_yen", costs=asdict(COSTS), dividends=False,
                seed=SEED, paths=PATHS, path_method="sha256-code-day-v1")
    return plan, groups


def boundary(when, cutoff, first):
    if when.tzinfo is None:
        raise ValueError("固定時刻のタイムゾーンが必要です")
    local = when.astimezone(JST)
    start = datetime.fromisoformat(cutoff).replace(hour=15, minute=30, tzinfo=JST)
    opening = datetime.combine(datetime.fromisoformat(first).date(), time(9), tzinfo=JST)
    if not start <= local < opening:
        raise ValueError("基準日引け後から初日の寄り付き前までに固定してください")


def destination(args, name):
    folder = (args.out / name).resolve()
    for src in (args.trial, args.history, args.ideas):
        if folder.is_relative_to(src.resolve()):
            raise ValueError("研究の出力先を本試験・履歴・モデル記録の外にしてください")
    return folder


def candidate_check(original, study, days, saved):
    append_sessions(original, days, saved)
    append_sessions(study, days, saved)
    data, window, stamp = prepare(study, days[0], days[-1])
    reference = portfolios(original, days)[WIDTH]
    rows = portfolios(data, days)[WIDTH]
    selected = market_gate(data[BENCHMARK_CODE], rows)
    if (window != days or reference != rows
            or selected != market_gate(original[BENCHMARK_CODE], reference)):
        raise ValueError("追加日の候補か注文条件が元の試験と異なります")
    return data, selected, stamp


def evaluate(plan, groups, data, records, stamp, lock_sha):
    days = plan["days"]
    result = weekly_replay.simulate(data, days, records, plan["menu"], plan["paths"])
    signals = sector_study.signals(data, records, groups)
    peers = sector_study.compare(data, days, records, signals, plan["paths"])
    if result["accounts"]["base"] != peers["accounts"]["base"]:
        raise ValueError("両研究の対照が一致しません")
    primary = result["versus_mechanical"]
    outcome = "compared"
    if primary["status"] == "no_fills":
        outcome = "no_fills"
    elif not result["selected_changes"]["mechanical"]["fills"]["paths"]:
        outcome = "identical_fills"
    benchmark = data[BENCHMARK_CODE]
    return dict(date=days[-1], start=days[0], stage="completed_research", data=stamp, lock_sha=lock_sha,
                primary=outcome, model_calls=0, paths=plan["paths"], dividends=False,
                benchmark=benchmark[-1].ac / benchmark[-len(days)].ac - 1,
                weekly=result, peers=peers, signals=signals)


def run(args, now):
    if now.tzinfo is None:
        raise ValueError("実行時刻のタイムゾーンが必要です")
    paths = list((args.trial / "protocol").glob("*.json"))
    if len(paths) != 1:
        raise ValueError("登録済み試験が1件必要です")
    trial_plan = checked(paths[0], args.plan_sha)
    calendar = checked(args.trial / "calendar.json", args.calendar_sha)
    path, market, days, due = load_trial(args.trial, calendar, now)
    _, saved = stored_sessions(args.trial, path, days, due, set(market))
    study = history(args.history)
    plan, groups = plan_for(args, trial_plan, market, study, days)
    cutoff = plan["date"]
    locks, scores = destination(args, "lock"), destination(args, "results")
    documents = list(locks.glob("*.json"))
    if args.action == "lock":
        boundary(now, cutoff, days[0])
        if documents or saved or any(scores.glob("*.json")) or any((args.trial / "scores").glob("*.json")):
            raise ValueError("既に固定済み、または記録があります")
        file = save_once(locks, cutoff, dict(plan, sealed_at=now.astimezone(JST).isoformat()), indent=2)
        return dict(status="locked", first=days[0], last=days[-1], sha256=hashlib.sha256(file.read_bytes()).hexdigest())
    if args.action not in ("check", "score") or not args.lock_sha or documents != [locks / f"{cutoff}.json"]:
        raise ValueError("固定した計画1件とその SHA-256 が必要です")
    try:
        doc = checked(documents[0], args.lock_sha)
    except ValueError as exc:
        raise ValueError("研究計画と固定時の SHA-256 が一致しません") from exc
    sealed = datetime.fromisoformat(doc.pop("sealed_at"))
    boundary(sealed, cutoff, days[0])
    if sealed > now or digest(doc) != digest(plan):
        raise ValueError("固定時刻・計画・資料・研究コードのいずれかが異なります")
    missing = [d for d in due if d not in saved]
    if args.action == "score" and (due != days or missing):
        raise ValueError("本試験の全営業日が必要です")
    if due and not missing:
        data, records, stamp = candidate_check(market, study, due, saved)
    if args.action == "check":
        return dict(status="missing" if missing else "checked", first=days[0], last=days[-1],
                    expected=len(due), saved=len(saved), missing=missing,
                    matched=len(due) if not missing else 0)
    if not verify_score(args.trial, trial_plan, days, due, market, missing):
        raise ValueError("本試験の採点完了を確認できません")
    if any(p.stem != days[-1] for p in scores.glob("*.json")):
        raise ValueError("異なる日の研究結果が保存されています")
    result = evaluate(plan, groups, data, records, stamp, args.lock_sha.lower())
    file = save_once(scores, days[-1], result, indent=2)
    return dict(status="scored", primary=result["primary"], result=str(file))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("lock", "check", "score"))
    for name in ("trial", "history", "ideas", "sectors", "source", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--plan-sha", required=True)
    parser.add_argument("--calendar-sha", required=True)
    parser.add_argument("--lock-sha")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run(args, datetime.now(JST)), ensure_ascii=False))
    except (OSError, TypeError, ValueError, KeyError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
