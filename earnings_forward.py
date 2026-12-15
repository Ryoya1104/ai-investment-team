"""価格候補への決算追加を初日前に固定し、元の試験の完了後に公表日基準で再現する。"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import earnings_portfolio
import weekly_forward
from dividend_replay import source_url
from earnings_study import parse_day, qualified, read, required
from forward_intake import load_trial, stored_sessions
from swing.backtest import BENCHMARK_CODE
from swing.forward import COSTS, JST, PATHS, digest
from swing.record_store import save_once
from trial_audit import verify_score
from trial_feed import checked
from weekly_review import history
from weekly_trials import SEED


def validate_scope(scope, symbols, last):
    if not isinstance(scope, dict) or scope.keys() != set(symbols) - {BENCHMARK_CODE}:
        raise ValueError("全対象会社の期末と累計月数が必要です")
    for item in scope.values():
        if (not isinstance(item, dict) or set(item) != {"period_end", "months"}
                or parse_day(item["period_end"]) >= parse_day(last) or type(item["months"]) is not int
                or item["months"] not in (3, 6, 9, 12)):
            raise ValueError("対象期間または累計月数が不正です")


def plan_for(args, registered, market, study, days):
    scope = read(args.scope)
    validate_scope(scope, market, days[-1])
    dependencies = weekly_forward.scripts()
    for name in ("earnings_forward", "earnings_portfolio", "earnings_audit", "earnings_window", "pullback_study"):
        dependencies[name] = digest(Path(__file__).with_name(name + ".py").read_text(encoding="utf-8"))
    return dict(date=registered["date"], stage="publication_replay", trial=digest(registered),
                calendar=args.calendar_sha.lower(), days=days, scope=scope, scripts=dependencies,
                history=weekly_forward.match_history(market, study, registered["date"]),
                primary="positive_vs_price", secondary="growth_vs_price", priority="price_first",
                metric="median_paired_net_yen", timing="initial_publication_day_next_session",
                market_filter=True, costs=asdict(COSTS), dividends=False, model_calls=0,
                paths=PATHS, seed=SEED, path_method="sha256-code-day-v1")


def selections(scope, rows, days, sources, now):
    """資料の取得日でなく、最初の公表日の翌営業日を仮定した研究。"""
    if not isinstance(rows, list):
        raise ValueError("会社ごとの初回開示の一覧が必要です")
    documents = {hashlib.sha256(p.read_bytes()).hexdigest() for p in sources if p.stat().st_size}
    seen, used = set(), set()
    counts = Counter()
    groups = dict(positive=[], growth=[])
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("開示記録が不正です")
        code = required(row, "code")
        if (code not in scope or code in seen or code != row["code"]
                or type(row["months"]) is not int or any(row[k] != v for k, v in scope[code].items())):
            raise ValueError("決算の重複、対象外または対象期の不一致です")
        seen.add(code)
        if (row["version"] != "initial" or not source_url(row["source"])
                or row["sha256"] not in documents or row["sha256"] in used):
            raise ValueError("初回公表の原本と出典を確認してください")
        required(row, "section")
        used.add(row["sha256"])
        published = datetime.fromisoformat(row["published"])
        if published.tzinfo is None or published > now:
            raise ValueError("初回公表時刻には時差が必要で、将来時刻は使えません")
        day = published.astimezone(JST).date().isoformat()
        if day < row["period_end"]:
            raise ValueError("対象期末と公表時刻の順序が不正です")
        if row["metric"] not in ("operating_profit", "incomparable"):
            raise ValueError("開示の指標が不正です")
        if day not in days[:-1]:
            # 当日引けの判定と試験内の翌営業日の指値がそろわない場合は対象外。
            counts["no_entry_day"] += 1
            continue
        if row["metric"] == "incomparable":
            required(row, "reason")
            counts["incomparable"] += 1
            continue
        fields = ("sales", "prior_sales", "op", "prior_op", "parent_million")
        if any(type(row[k]) is not int for k in fields) or min(row["sales"], row["prior_sales"]) <= 0:
            raise ValueError("連結の営業利益等を百万円単位で確認してください")
        counts["comparable"] += 1
        if qualified(row):
            event = dict(code=code, release=day)
            groups["growth"].append(event)
            if row["parent_million"] > 0:
                groups["positive"].append(event)
    if seen != scope.keys() or used != documents:
        raise ValueError("全社の初回開示または照合原本の過不足があります")
    for events in groups.values():
        events.sort(key=lambda e: (e["release"], e["code"]))
    return groups, dict(counts)


def evaluate(plan, window, data, records, stamp, lock_sha, rows, sources, now):
    groups, counts = selections(plan["scope"], rows, window, sources, now)
    result = earnings_portfolio.simulate(data, window, records, groups, plan["paths"])
    # 既存の同一口座比較を使う。相場条件を外す診断用の口座は対象に含めない。
    accounts = {name: result["accounts"][name] for name in ("base", "positive", "growth")}
    main = accounts["positive"]
    added = sum(r["counts"].get("filled", 0) for r in main["outcomes"])
    if not counts.get("comparable"):
        status = "no_comparable"
    elif main["comparison"]["status"] == "no_fills":
        status = "no_fills"
    elif not added:
        status = "no_added_fills"
    else:
        status = "compared"
    return dict(date=window[-1], start=window[0], stage=plan["stage"], status=status, data=stamp,
                lock_sha=lock_sha, initial_releases=digest(sorted(rows, key=lambda r: r["code"])),
                coverage=counts, accounts=accounts, primary=plan["primary"], model_calls=0,
                paths=plan["paths"], dividends=False, costs=plan["costs"], without_issuer=result["without_issuer"])


def run(args, now):
    if now.tzinfo is None:
        raise ValueError("確認時刻にはタイムゾーンが必要です")
    files = list((args.trial / "protocol").glob("*.json"))
    if len(files) != 1:
        raise ValueError("本試験の計画が必要です")
    registered = checked(files[0], args.plan_sha)
    calendar = checked(args.trial / "calendar.json", args.calendar_sha)
    path, market, days, due = load_trial(args.trial, calendar, now)
    _, saved = stored_sessions(args.trial, path, days, due, set(market))
    study = history(args.history)
    plan = plan_for(args, registered, market, study, days)
    for folder in (args.out, args.out / "lock", args.out / "results"):
        if any(folder.resolve().is_relative_to(src.resolve()) for src in (args.trial, args.history)):
            raise ValueError("研究の出力先は本試験・履歴の外にしてください")
    locks, results = args.out / "lock", args.out / "results"
    documents = list(locks.glob("*.json"))
    cutoff = plan["date"]
    if args.action == "lock":
        weekly_forward.boundary(now, cutoff, days[0])
        if documents or saved or any(results.glob("*.json")) or any((args.trial / "scores").glob("*.json")):
            raise ValueError("固定済み、または日足か採点の記録があります")
        file = save_once(locks, cutoff, dict(plan, sealed_at=now.astimezone(JST).isoformat()), indent=2)
        return dict(status="locked", first=days[0], last=days[-1], companies=len(plan["scope"]),
                    sha256=hashlib.sha256(file.read_bytes()).hexdigest())
    if (args.action not in ("check", "score") or not args.lock_sha
            or documents != [locks / (cutoff + ".json")]):
        raise ValueError("固定した計画1件と SHA-256 が必要です")
    document = checked(documents[0], args.lock_sha)
    sealed = datetime.fromisoformat(document.pop("sealed_at"))
    weekly_forward.boundary(sealed, cutoff, days[0])
    if sealed > now or digest(document) != digest(plan):
        raise ValueError("計画・対象・研究コードまたは時刻が異なります")
    missing = [d for d in due if d not in saved]
    if args.action == "score" and (days != due or missing):
        raise ValueError("本試験の全営業日が必要です")
    if due and not missing:
        data, records, stamp = weekly_forward.candidate_check(market, study, due, saved)
    if args.action == "check":
        return dict(status="missing" if missing else "checked", companies=len(plan["scope"]), expected=len(due),
                    saved=len(saved), missing=missing, matched=0 if missing else len(due))
    if not verify_score(args.trial, registered, days, due, market, missing):
        raise ValueError("本試験の採点完了を確認できません")
    if any(p.stem != days[-1] for p in results.glob("*.json")):
        raise ValueError("異なる試験日の結果が既にあります")
    if not args.releases or not args.source:
        raise ValueError("公表記録と照合する原本を指定してください")
    result = evaluate(plan, days, data, records, stamp, args.lock_sha.lower(), read(args.releases),
                      args.source, now)
    file = save_once(results, days[-1], result, indent=2)
    return dict(status=result["status"], result=str(file))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("lock", "check", "score"))
    for name in ("trial", "history", "scope", "out"):
        ap.add_argument("--" + name, type=Path, required=True)
    ap.add_argument("--plan-sha", required=True)
    ap.add_argument("--calendar-sha", required=True)
    ap.add_argument("--lock-sha")
    ap.add_argument("--releases", type=Path)
    ap.add_argument("--source", type=Path, action="append")
    args = ap.parse_args(argv)
    try:
        print(json.dumps(run(args, datetime.now(JST)), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
