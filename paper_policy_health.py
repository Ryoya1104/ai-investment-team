"""事前固定した20営業日の記録状況を、候補や途中成績を表示せずに点検する。"""
import argparse
from collections import Counter
from copy import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path

import light_study
import paper_book as book
import paper_policy_forward as forward
from swing.forward import JST
from team_forward import stamp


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
    for i, (day, following) in enumerate(zip(days, days[1:] + [plan["after"]])):
        deadline = book.moment(following, 9)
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
    return dict(state, status="attention" if alert else state["status"], counts=dict(counts),
                waiting=waiting, overdue=overdue, expired=expired, missing_answers=missing,
                audit_issues=issues, model_calls=0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args(argv)
    try:
        report = inspect(args, datetime.now(JST))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, AttributeError):
        parser.error("固定時の指紋、計画、コードと帳簿の連続性を確認してください")
    print(json.dumps(report, ensure_ascii=False))
    return int(report["status"] == "attention")


if __name__ == "__main__":
    raise SystemExit(main())
