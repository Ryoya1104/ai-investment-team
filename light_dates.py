"""候補の発表予定日、公表履歴の変更および直近決算との対応を検査する。"""
from __future__ import annotations

import argparse
import calendar
import re
from datetime import date, datetime

import light_history
from light_fins import local
from light_windows import load_client, root_dir
from swing.forward import JST, digest

DIRECTORY = "earnings-dates"


def validate(rows, code, received):
    if not isinstance(rows, list) or not rows:
        raise ValueError("発表予定日の公表履歴がありません")
    seen = set()
    for row in rows:
        published, scheduled = row["PubDate"], row["SchDate"]
        key = published, row["FQName"]
        if (row["Code"] != code or key in seen
                or row["FQName"] not in {"1Q", "2Q", "3Q", "FY"}
                or date.fromisoformat(published).isoformat() != published
                or published > local(received).date().isoformat()
                or scheduled != "" and date.fromisoformat(scheduled).isoformat() != scheduled):
            raise ValueError("発表予定日または公表日が不正です")
        year_end = row["FYE"]
        if year_end != "0299":
            if not re.fullmatch("[0-9]{4}", year_end):
                raise ValueError("決算期末が不正です")
            date(2000, int(year_end[:2]), int(year_end[2:]))
        seen.add(key)


def as_of(root, day, code, cutoff):
    return light_history.stored_code(root, day, code, cutoff, DIRECTORY, validate)


def refresh(client, root, day, *, clock, can_request=lambda: True):
    start = local(clock())
    study = light_history.candidates(root, day, start)
    codes = [c["code"] for c in study["candidates"]]
    statuses = {}
    for code in codes:
        data = as_of(root, day, code, start)
        if (not data or data["status"] not in ("observed", "empty")) and can_request():
            data = light_history.capture_code(client, root, day, code, clock,
                                              DIRECTORY, "/fins/earnings-date", validate)
        statuses[code] = data["status"] if data else "pending"
    return statuses


def year_end(day):
    end = date.fromisoformat(day)
    if end.month == 2 and end.day == calendar.monthrange(end.year, 2)[1]:
        return "0299"
    return end.strftime("%m%d")


def actual_match(rows, current):
    if current is None:
        return None
    eligible = [r for r in rows if r["FQName"] == current["CurPerType"]
                and r["PubDate"] <= current["DiscDate"]]
    if not eligible:
        return None
    plan = max(eligible, key=lambda r: r["PubDate"])
    if (plan["SchDate"] != current["DiscDate"] or plan["FYE"] != year_end(current["CurFYEn"])):
        return None
    return plan["PubDate"]


def estimate(rows, current, day, review_day):
    latest = {}
    changes = {}
    visible = sorted((r for r in rows if r["PubDate"] <= day), key=lambda r: r["PubDate"])
    for row in visible:
        quarter = row["FQName"]
        old = latest.get(quarter)
        # 前年の同じ区分と区別。前の予定日に達する前の再公表だけを日程変更として扱う。
        changes[quarter] = None
        if (old and old["FYE"] == row["FYE"] and old["SchDate"] >= row["PubDate"]
                and row["SchDate"] != old["SchDate"]):
            changes[quarter] = old["SchDate"]
        latest[quarter] = row
    known, undecided = [], []
    for quarter, plan in latest.items():
        if (current and quarter == current["CurPerType"] and plan["PubDate"] <= current["DiscDate"]
                and plan["FYE"] == year_end(current["CurFYEn"])):
            continue
        item = {k: plan[k] for k in ("PubDate", "SchDate", "FQName", "FYE")}
        item["previous"] = changes[quarter]
        if not plan["SchDate"]:
            if ((current and plan["PubDate"] >= current["DiscDate"])
                    or (not current and plan["PubDate"] == visible[-1]["PubDate"])
                    or (changes[quarter] or "") >= review_day):
                undecided.append(item)
        elif plan["SchDate"] >= review_day:
            known.append(item)
    upcoming = sorted(known, key=lambda r: (r["SchDate"], r["FQName"]))
    return dict(match=actual_match(visible, current), upcoming=upcoming, undecided=undecided)


def attach(root, record):
    day = record["date"]
    at = local(datetime.fromisoformat(record["reviewed"]))
    results = {}
    for entry in record["entries"]:
        code = entry["code"]
        source = as_of(root, day, code, at)
        if source is None:
            results[code] = dict(status="pending")
            continue
        item = dict(status=source["status"], received=source["received"], sha256=digest(source))
        if item["status"] == "observed":
            item.update(estimate(source["rows"], entry.get("current"), day, at.date().isoformat()))
        results[code] = item
    return results


def counts(results):
    return dict(sha256=digest(results), matched=sum(bool(p.get("match")) for p in results.values()),
                scheduled=sum(bool(p.get("upcoming")) for p in results.values()),
                unset=sum(bool(p.get("undecided")) for p in results.values()),
                pending=sum(p["status"] not in {"observed", "empty"} for p in results.values()))


def main(argv=None):
    import light_links
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--fetch", action="store_true", help="対象候補の発表予定を取得する")
    args = parser.parse_args(argv)
    day, root = args.date.isoformat(), root_dir()
    clock = lambda: datetime.now(JST)
    if args.fetch:
        refresh(load_client(), root, day, clock=clock)
    record = light_links.build(root, day, clock())
    summary = counts(attach(root, record))
    print(f"{day}　発表予定　候補 {len(record['entries'])}社　直近発表と予定が一致 {summary['matched']}社　"
          f"今後の予定あり {summary['scheduled']}社　未定の公表 {summary['unset']}社　"
          f"取得未確認 {summary['pending']}社")
    return int(summary["pending"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
