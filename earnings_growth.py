"""Merge price/volume and earnings-growth discovery into one review input."""

import argparse
import json
import sys
from pathlib import Path

from investment_team import JST, calendar_date, timestamp, validate_input
from price_volume import available_bars, bar_values, discover as discover_prices


def latest_growth(row, as_of):
    entries = row.get("earnings_growth", [])
    if not isinstance(entries, list):
        raise ValueError("earnings_growth は配列で指定してください。")
    latest, seen = None, set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("業績の各記録はオブジェクトで指定してください。")
        available_at = timestamp(entry.get("available_at"), "業績数値の利用可能時刻")
        if available_at > as_of:
            continue
        period = calendar_date(entry.get("period_end"), "決算対象期間の末日")
        if period > available_at.astimezone(JST).date():
            raise ValueError("実績の対象期間末日が利用可能時刻より後です。")
        key = (period, available_at)
        if key in seen:
            raise ValueError("同じ決算期・利用可能時刻の業績数値が重複しています。")
        seen.add(key)
        if latest is None or key > latest[0]:
            latest = (key, entry)
    return latest[1] if latest else None


def candidate_from_row(data, row, route):
    as_of = timestamp(data["as_of"], "判断時刻")
    dates = tuple(calendar_date(data["price_volume_policy"][key], key)
                  for key in ("comparison_date", "signal_date"))
    bars = available_bars(row, dates, as_of)
    evidence = [bar["evidence"] for bar in bars]
    extra = row.get("evidence", [])
    if not isinstance(extra, list) or any(not isinstance(item, dict) for item in extra):
        raise ValueError("追加資料はオブジェクトの配列で指定してください。")
    evidence.extend(item for item in extra if timestamp(item.get("available_at"), "資料の利用可能時刻") <= as_of)
    candidate = {key: row[key] for key in ("code", "name", "earnings_events", "stop_price_yen") if key in row}
    candidate.update(evidence=evidence, discovery_routes=[route])
    if bars:
        price, _ = bar_values(bars[-1])
        candidate["reference_price"] = {"yen": str(price), "evidence_id": bars[-1]["evidence"]["id"]}
    return candidate


def discover(data):
    # The price path validates common fields and reports each candidate's exclusion reason.
    result = discover_prices(data)
    selected = {candidate["code"]: candidate for candidate in result["candidates"]}
    for candidate in selected.values():
        candidate["discovery_routes"] = ["price_volume"]

    policy = data.get("earnings_growth_policy")
    fields = ("min_revenue_growth_bps", "min_operating_profit_growth_bps")
    if not isinstance(policy, dict) or any(type(policy.get(field)) is not int for field in fields):
        raise ValueError("業績の成長率条件をベーシスポイントの整数で指定してください。")
    as_of = timestamp(data["as_of"], "判断時刻")
    checks = []
    for row in data["universe"]:
        code = row["code"]
        entry = latest_growth(row, as_of)
        if entry is None:
            checks.append({"code": code, "status": "insufficient_data", "reasons": ["missing_growth_data"]})
            continue
        if any(type(entry.get(field)) is not int for field in ("revenue_growth_bps", "operating_profit_growth_bps")):
            raise ValueError("業績成長率は整数で指定してください。")
        sources = [
            item for item in row.get("evidence", [])
            if isinstance(item, dict) and item.get("id") == entry.get("evidence_id")
            and item.get("type") == "financial"
            and timestamp(item.get("available_at"), "決算資料の利用可能時刻") <= as_of
        ]
        if len(sources) != 1:
            raise ValueError("業績数値に対応する公開済みの決算資料を一つ指定してください。")
        if timestamp(sources[0]["available_at"], "決算資料の利用可能時刻") > timestamp(entry["available_at"], "業績数値の利用可能時刻"):
            raise ValueError("業績数値の利用可能時刻が決算資料より前です。")
        reasons = []
        for field in ("revenue_growth_bps", "operating_profit_growth_bps"):
            if entry[field] < policy["min_" + field]:
                reasons.append(field + "_below_minimum")
        checks.append({
            "code": code, "status": "excluded" if reasons else "selected",
            "reasons": reasons or ["earnings_growth_thresholds_met"],
            "growth": entry, "evidence_ids": [sources[0]["id"]],
        })
        if reasons:
            continue
        if code in selected:
            selected[code]["discovery_routes"].append("earnings_growth")
            continue

        selected[code] = candidate_from_row(data, row, "earnings_growth")

    result["candidates"] = list(selected.values())
    result["earnings_growth_discovery"] = {"policy": policy, "checks": checks}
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
