"""Merge a research drop-then-rebound signal with the other discovery paths."""

import argparse
import json
import sys
from decimal import Decimal, DecimalException
from pathlib import Path

from earnings_growth import candidate_from_row
from investment_team import JST, calendar_date, timestamp, validate_input
from news_discovery import discover as discover_news
from price_volume import available_bars


def discover(data):
    result = discover_news(data)
    selected = {candidate["code"]: candidate for candidate in result["candidates"]}
    policy = data.get("reversal_policy")
    if not isinstance(policy, dict):
        raise ValueError("reversal_policy を指定してください。")
    dates = [calendar_date(policy.get(key), key) for key in ("before_date", "low_date", "rebound_date")]
    as_of = timestamp(data["as_of"], "判断時刻")
    if not dates[0] < dates[1] < dates[2] <= as_of.astimezone(JST).date():
        raise ValueError("下落前・下落後・反発の取引日を判断日以前の順に指定してください。")
    minimum_drop, minimum_rebound = (policy.get(key) for key in ("min_drop_bps", "min_rebound_bps"))
    if type(minimum_drop) is not int or not 0 < minimum_drop < 10000 or type(minimum_rebound) is not int or minimum_rebound <= 0:
        raise ValueError("下落幅は1～9999、反発幅は正の整数のベーシスポイントで指定してください。")
    checks = []
    for row in data["universe"]:
        code = row["code"]
        bars = available_bars(row, dates, as_of)
        if len(bars) != 3:
            checks.append({"code": code, "status": "insufficient_data", "reasons": ["missing_reversal_bar"]})
            continue
        evidence = [bar["evidence"] for bar in bars]
        validate_input({"synthetic": data["synthetic"], "as_of": data["as_of"],
                        "candidates": [{"code": code, "evidence": evidence}]})
        try:
            if any(not isinstance(bar.get("close_yen"), str) for bar in bars):
                raise ValueError
            before, low, rebound = [Decimal(bar["close_yen"]) for bar in bars]
            if any(not price.is_finite() or price <= 0 for price in (before, low, rebound)):
                raise ValueError
        except (DecimalException, ValueError):
            raise ValueError("反発の判定には正の終値を文字列で指定してください。") from None
        reasons = []
        if (before - low) * 10000 < before * minimum_drop:
            reasons.append("drop_below_minimum")
        if (rebound - low) * 10000 < low * minimum_rebound:
            reasons.append("rebound_below_minimum")
        checks.append({
            "code": code, "status": "excluded" if reasons else "selected",
            "reasons": reasons or ["drop_and_rebound_thresholds_met"],
            "drop_pct": f"{(before-low)/before*100:.2f}",
            "rebound_pct": f"{(rebound-low)/low*100:.2f}",
            "evidence_ids": [item["id"] for item in evidence],
        })
        if reasons:
            continue
        if code not in selected:
            selected[code] = candidate_from_row(data, row, "reversal")
        else:
            selected[code]["discovery_routes"].append("reversal")
        candidate = selected[code]
        known_ids = {item["id"] for item in candidate["evidence"]}
        candidate["evidence"].extend(item for item in evidence if item["id"] not in known_ids)
        candidate["reference_price"] = {"yen": str(rebound), "evidence_id": evidence[-1]["id"]}
    result["candidates"] = list(selected.values())
    result["reversal_discovery"] = {"policy": policy, "checks": checks}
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
