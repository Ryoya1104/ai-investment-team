"""登録済み楽天チャートとJ-Quantsの日足を読み取り専用で照合する。"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path

from forward_intake import load_trial, stored_sessions
from light_day import FIELDS, checked_bar, index_rows
from swing.dividends import unique
from swing.forward import JST
from trial_feed import checked


def compare(root, light, plan_sha, calendar_sha, through, now):
    plans = list((root / "protocol").glob("*.json"))
    if len(plans) != 1:
        raise ValueError("登録済みの試験が必要です")
    checked(plans[0], plan_sha)
    calendar = checked(root / "calendar.json", calendar_sha)
    plan, market, days, due = load_trial(root, calendar, now)
    if through not in [plan.stem, *due] or through > now.astimezone(JST).date().isoformat():
        raise ValueError("基準日か引け後の対象営業日を指定してください")
    _, saved = stored_sessions(root, plan, days, due, set(market))
    saved[plan.stem] = {code: [b.o, b.h, b.l, b.c, b.volume]
                        for code, series in market.items() for b in series[-1:]}
    missing, differences = [], []
    matched = 0
    targets = [plan.stem] + [d for d in due if d <= through]
    for day in targets:
        path = light / "bars" / f"{day}.json"
        if day not in saved:
            missing.append({"date": day, "source": "rss"})
        if not path.exists():
            missing.append({"date": day, "source": "jquants"})
            continue
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
        if data["date"] != day:
            raise ValueError("日足の保存日がファイル名と異なります")
        rows = index_rows(data["rows"], day)
        if day not in saved:
            continue
        for code, values in sorted(saved[day].items()):
            b = checked_bar(rows[code]) if code in rows else None
            if b is None:
                missing.append({"date": day, "source": "jquants", "code": code})
                continue
            actual = [b.o, b.h, b.l, b.c, b.volume]
            fields = [k for k, x, y in zip(FIELDS[:5], actual, values) if x != y]
            if fields:
                differences.append({"date": day, "code": code, "fields": fields})
            else:
                matched += 1
    return {"status": "review" if differences else "missing" if missing else "matched",
            "through": through, "days": len(targets), "symbols": len(market),
            "expected": len(targets) * len(market), "matched": matched,
            "missing": missing, "differences": differences}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--light", type=Path, required=True)
    parser.add_argument("--plan-sha", required=True)
    parser.add_argument("--calendar-sha", required=True)
    parser.add_argument("--through", required=True)
    args = parser.parse_args(argv)
    try:
        date.fromisoformat(args.through)
        result = compare(args.root, args.light, args.plan_sha, args.calendar_sha,
                         args.through, datetime.now(JST))
    except (OSError, TypeError, KeyError, ValueError, OverflowError, IndexError):
        result = {"status": "invalid"}
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] != "matched")


if __name__ == "__main__":
    raise SystemExit(main())
