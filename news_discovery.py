"""Add recent disclosed events to the price and earnings candidate pool."""

import argparse
import json
import sys
from datetime import timedelta
from pathlib import Path

from earnings_growth import candidate_from_row, discover as discover_earnings
from investment_team import timestamp, validate_input


def current_events(row, as_of):
    events = row.get("news_events", [])
    if not isinstance(events, list):
        raise ValueError("news_events は配列で指定してください。")
    latest, revisions, evidence_ids = {}, set(), set()
    for event in events:
        if not isinstance(event, dict):
            raise ValueError("ニュースの各記録はオブジェクトで指定してください。")
        available = timestamp(event.get("available_at"), "ニュースの利用可能時刻")
        if available > as_of:
            continue
        for field in ("event_id", "category", "evidence_id"):
            if not isinstance(event.get(field), str) or not event[field].strip():
                raise ValueError("ニュースには発表ID・分類・資料IDが必要です。")
        if type(event.get("retracted")) is not bool:
            raise ValueError("ニュースの取り下げ状態を真偽値で指定してください。")
        published = timestamp(event.get("published_at"), "発表の初回公表時刻")
        if published > available:
            raise ValueError("初回公表時刻が利用可能時刻より後です。")
        evidence_ids.add(event["evidence_id"])
        key = (event["event_id"], available)
        if key in revisions:
            raise ValueError("同じ発表ID・利用可能時刻のニュースが重複しています。")
        revisions.add(key)
        old = latest.get(event["event_id"])
        if old is None or available > old[0]:
            latest[event["event_id"]] = (available, event)
    return list(latest.values()), evidence_ids


def discover(data):
    result = discover_earnings(data)
    selected = {candidate["code"]: candidate for candidate in result["candidates"]}
    policy = data.get("news_policy")
    if not isinstance(policy, dict):
        raise ValueError("news_policy を指定してください。")
    categories, age = policy.get("categories"), policy.get("max_age_days")
    if (
        not isinstance(categories, list) or not categories
        or any(not isinstance(value, str) or not value.strip() for value in categories)
        or len(categories) != len(set(categories))
        or type(age) is not int or age < 0
    ):
        raise ValueError("重複のないニュース分類と0以上の経過日数を指定してください。")
    as_of = timestamp(data["as_of"], "判断時刻")
    checks = []
    for row in data["universe"]:
        events, event_evidence_ids = current_events(row, as_of)
        visible_ids = set()
        matching, rejected = [], []
        for available, event in events:
            sources = [item for item in row.get("evidence", [])
                       if isinstance(item, dict) and item.get("id") == event["evidence_id"]
                       and item.get("type") == "news"]
            if len(sources) != 1 or timestamp(sources[0].get("available_at"), "ニュース資料の利用可能時刻") > available:
                raise ValueError("ニュースの出所に対応する公開済みの資料を一つ指定してください。")
            if event["retracted"]:
                reason = "retracted"
            else:
                visible_ids.add(event["evidence_id"])
                if event["category"] not in categories:
                    reason = "category_not_enabled"
                elif as_of - timestamp(event["published_at"], "発表の初回公表時刻") > timedelta(days=age):
                    reason = "event_too_old"
                else:
                    matching.append(event)
                    continue
            rejected.append({"event_id": event["event_id"], "reason": reason})
        code = row["code"]
        if matching and code not in selected:
            selected[code] = candidate_from_row(data, row, "news")
        elif matching:
            selected[code]["discovery_routes"].append("news")
        if code in selected:
            selected[code]["evidence"] = [
                item for item in selected[code]["evidence"]
                if item["id"] not in event_evidence_ids or item["id"] in visible_ids
            ]
        checks.append({
            "code": code, "status": "selected" if matching else ("excluded" if events else "insufficient_data"),
            "matching_events": matching, "excluded_events": rejected,
        })

    result["candidates"] = list(selected.values())
    result["news_discovery"] = {"policy": policy, "checks": checks}
    if result["candidates"]:
        validate_input(result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8-sig"))
        print(json.dumps(discover(data), indent=2))
        return 0
    except (OSError, ValueError) as error:
        print(f"実行エラー　{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
