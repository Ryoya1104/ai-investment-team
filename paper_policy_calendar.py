"""採点後だけ、保有期限までに予定された決算を避ける仮説を6口座で再生する。"""
import argparse
from datetime import date, datetime
import hashlib
import json
from pathlib import Path

from earnings_study import read
import paper_book as book
import paper_policy_replay as replay
from paper_policy_stress import changed, material
from session_weekly_effects import contrast
from swing.forward import JST, digest
from swing.jquants import business_days
from swing.synthetic import business_dates
import team_inputs
from team_session import Pending


def schedule_days(args, report, samples):
    if args.demo:
        days = business_dates(samples[0][0], len(samples)+book.RULES["days"]+1)
        for i, sample in enumerate(samples):
            sample[3]["S01"]["schedule"] = days[5] if i == 0 else days[-1]
        return days

    path, = (args.out/"plan").glob("*.json")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != report["lock_sha"]:
        raise ValueError("事前計画の指紋が一致しません")
    plan = json.loads(raw)
    calendar = read(args.home/"calendar"/path.name)
    if calendar.pop("checksum") != plan["calendar"] or digest(calendar) != plan["calendar"]:
        raise ValueError("初日前の営業日表が変わりました")
    rows = [r for r in book.history(args.home, args.start) if r["date"] in plan["days"]]
    if digest(rows) != report["journal"]:
        raise ValueError("確定記録が変わりました")
    for row, (day, _, _, firms, _, expired) in zip(rows, samples, strict=True):
        if row["date"] != day:
            raise ValueError("日付が異なります")
        if expired:
            continue
        snapshot = team_inputs.load(args.home/"sessions"/day/"inputs"/(day+".json"))
        if digest(snapshot) != row["source"] or any(
                snapshot["report"]["rows"][label]["schedule"] != firm["schedule"]
                for label, firm in firms.items()):
            raise ValueError("当初の選考と決算予定が一致しません")
    return business_days(calendar["sessions"])[1:]


def compare(before, after, excluded, labels):
    diff = contrast(after, before)
    changes = changed(before, after, "signal")
    removed = [o["signal"] for o in before["orders"]
               if labels[o["signal"], o["code"]] in excluded.get(o["signal"], [])]
    replaced = [o["signal"] for o in after["orders"] if o["signal"] in removed]
    return dict(status=diff["status"], delta=diff["delta"], weeks=diff["weeks"],
                old_net=before["net"], new_net=after["net"], fees=after["fees"],
                old_drawdown_pct=before["drawdown"], new_drawdown_pct=after["drawdown"],
                removed_orders=removed, replacements=replaced,
                later_changes=[d for d in changes if d not in removed],
                fill_changes=changed(before, after, "fill"), trades=after["trades"],
                active=after["active"], pending=after["pending"], unfilled=after["unfilled"])


def selection(report, samples, days):
    horizon = book.RULES["days"]
    if (len(days) < len(samples)+horizon or days != sorted(set(days))
            or days[:len(samples)] != [s[0] for s in samples]
            or days[1:len(samples)+1] != [s[1] for s in samples]):
        raise ValueError("最終日の保有期限までの営業日表が必要です")
    baseline = replay.compare(samples)
    if any(digest(baseline[k]) != digest(report[k]) for k in ("accounts", "days", "expired", "missing_answers")):
        raise ValueError("元の6口座を再現できません")
    retained, excluded, labels = [], {}, {}
    for i, (day, tomorrow, market, firms, answers, expired) in enumerate(samples):
        keep = {}
        if not expired:
            for label, firm in firms.items():
                labels[day, firm["code"]] = label
                scheduled = date.fromisoformat(firm["schedule"])
                if (scheduled - date.fromisoformat(day)).days <= book.RULES["earnings_days"]:
                    raise ValueError("審査済みの候補と予定日が整合しません")
                if scheduled <= date.fromisoformat(days[i+horizon]):
                    excluded.setdefault(day, []).append(label)
                else:
                    keep[label] = firm
        retained.append((day, tomorrow, market, keep, answers, expired))
    return retained, excluded, labels


def analyze(report, samples, days):
    retained, excluded, labels = selection(report, samples, days)
    horizon = book.RULES["days"]
    groups = replay.compare(retained)["accounts"]
    changes = {p: {arm: compare(report["accounts"][p][arm], wallet, excluded, labels)
                   for arm, wallet in group.items()} for p, group in groups.items()}
    return dict(stage="post_score" if "lock_sha" in report else "synthetic",
                source=digest(report), model_calls=0, horizon=horizon, excluded=excluded,
                incomplete_coverage=bool(report["expired"] or report["missing_answers"]),
                accounts=changes, primary=contrast(groups["switch"]["lead"], groups["value"]["lead"]),
                secondary={p: {a: contrast(group["lead"], group[a]) for a in ("single", "rule")}
                           for p, group in groups.items()})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("root", "home", "out"):
        parser.add_argument("--"+key, type=Path)
    parser.add_argument("--start")
    parser.add_argument("--sha")
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args(argv)
    try:
        report, samples = material(args, datetime.now(JST))
        days = schedule_days(args, report, samples)
        print(json.dumps(analyze(report, samples, days), allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, Pending) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
