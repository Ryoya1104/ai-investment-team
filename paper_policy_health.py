"""事前固定した20営業日の記録状況を、候補や途中成績を表示せずに点検する。"""
import argparse
from collections import Counter
from copy import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path

from light_fins import stamp_id
import light_health
from light_roster import read_snapshot
import light_study
import team_inputs
import paper_book as book
import paper_policy_forward as forward
from swing.forward import JST, digest
from team_forward import stamp


def nightly(args, logs, day, deadline, row):
    start = book.moment(day, 20, 15)
    recorded = stamp(row["recorded"]) if row else None
    confirmed = recorded is not None and recorded < deadline
    source = None
    if confirmed:
        path = args.home/"sessions"/day/"inputs"/(day+".json")
        if path.is_file():
            snapshot = team_inputs.load(path)
            if digest(snapshot) == row["source"] and snapshot["version"] == 4:
                source = snapshot

    attempts = incomplete = errors = 0
    result = None
    for log in logs:
        at = log["started"]
        if at >= deadline or (confirmed and at > recorded):
            break
        if at < start and log.get("finished", at) < start:
            continue
        attempts += 1
        if ("finished" not in log or log["finished"] >= deadline
                or (confirmed and log["finished"] > recorded)):
            incomplete += 1
            continue
        if log["state"] == "error":
            errors += 1
            continue
        path = args.root/"runs"/stamp_id(at)/(at.date().isoformat()+".json")
        run, _ = read_snapshot(path, path.stem)
        if stamp(run["started"]) != at or stamp(run["finished"]) != log["finished"]:
            raise ValueError("起動履歴が変わりました")
        links = [e for e in run.get("events", []) if e["kind"] == "links" and e["date"] == day]
        if len(links) != 1 or links[0]["status"] != "checked":
            continue
        reviewed = stamp(links[0]["reviewed"])
        if not max(start, at) <= reviewed <= log["finished"]:
            continue
        if confirmed and (not source or source.get("run_sha256") != digest(run)
                          or stamp(source["report"]["cutoff"]) != reviewed):
            continue
        result = "recovered" if incomplete or errors else "checked"
        break
    if result is None:
        result = "unconfirmed" if attempts else "missing"
    return dict(attempts=attempts, incomplete=incomplete, errors=errors, state=result)


def inspect(args, now):
    check = copy(args)
    check.action = "check"
    state = forward.run(check, now)
    path, = (args.out/"plan").glob("*.json")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.sha.lower():
        raise ValueError("点検中に計画が変わりました")
    plan = json.loads(raw)
    days = plan["days"]
    rows = [r for r in book.history(args.home, args.start) if days[0] <= r["date"] <= days[-1]]
    if len(rows) != state["recorded"] or [r["date"] for r in rows] != days[:len(rows)]:
        raise ValueError("点検中に確定記録が変わりました")

    counts = Counter()
    overdue, expired, missing, issues = [], [], [], []
    waiting = None
    runs = {}
    include_runs = getattr(args, "runs", False)
    if include_runs:
        _, logs = light_health.records(args.root, now.astimezone(JST))
    for i, (day, following) in enumerate(zip(days, days[1:] + [plan["after"]])):
        deadline = book.moment(following, 9)
        if include_runs and now >= book.moment(day, 20, 15):
            row = rows[i] if i < len(rows) else None
            runs[day] = nightly(args, logs, day, deadline, row)
        if i < len(rows):
            row = rows[i]
            counts["recorded"] += 1
            if stamp(row["recorded"]) >= deadline:
                expired.append(day)
            elif row["firms"] and not row["trial"]:
                missing.append(day)
            # 照合票だけを読む。価格・選考・回答の復元は採点まで行わない。
            try:
                light_study.inputs(args.root, day)
            except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, AttributeError):
                issues.append(day)
        elif now >= deadline:
            overdue.append(day)
            counts["overdue"] += 1
        elif now >= book.moment(day, 20, 15):
            waiting = dict(day=day, deadline=deadline.isoformat())
            counts["waiting"] += 1
        else:
            counts["upcoming"] += 1

    alert = overdue or expired or missing or issues
    if include_runs:
        state["runs"] = runs
        alert = alert or any(runs[r["date"]]["state"] in ("missing", "unconfirmed")
                             for r in rows if r["date"] in runs)
    return dict(state, status="attention" if alert else state["status"], counts=dict(counts),
                waiting=waiting, overdue=overdue, expired=expired, missing_answers=missing,
                audit_issues=issues, model_calls=0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--runs", action="store_true", help="夜間起動と当初の選考資料を照合")
    args = parser.parse_args(argv)
    try:
        report = inspect(args, datetime.now(JST))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, AttributeError):
        parser.error("固定時の指紋、計画、コードと帳簿・起動履歴の連続性を確認してください")
    print(json.dumps(report, ensure_ascii=False))
    return int(report["status"] == "attention")


if __name__ == "__main__":
    raise SystemExit(main())
