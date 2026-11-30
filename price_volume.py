"""Create AI review inputs from historical price and volume observations."""

import argparse
import json
import sys
from decimal import Decimal, DecimalException
from pathlib import Path

from investment_team import JST, calendar_date, timestamp, validate_input


def available_bars(row, dates, as_of):
    bars = row.get("bars")
    if not isinstance(bars, list):
        raise ValueError("bars は配列で指定してください。")
    latest = {}
    revisions = set()
    for bar in bars:
        if not isinstance(bar, dict):
            raise ValueError("日足はオブジェクトで指定してください。")
        session = calendar_date(bar.get("session_date"), "日足の取引日")
        if session not in dates:
            continue
        evidence = bar.get("evidence")
        if not isinstance(evidence, dict) or evidence.get("type") != "chart":
            raise ValueError("日足には株価資料の出所が必要です。")
        observed = timestamp(evidence.get("available_at"), "株価資料の利用可能時刻")
        if observed > as_of:
            continue
        if observed.astimezone(JST).date() < session:
            raise ValueError("日足の利用可能時刻が取引日より前です。")
        revision = (session, observed)
        if revision in revisions:
            raise ValueError("同じ取引日・利用可能時刻の日足が重複しています。")
        revisions.add(revision)
        previous = latest.get(session)
        if previous is None or observed > previous[0]:
            latest[session] = (observed, bar)
    return [latest[day][1] for day in dates if day in latest]


def bar_values(bar):
    raw_price = bar.get("close_yen")
    volume = bar.get("volume")
    if not isinstance(raw_price, str) or type(volume) is not int or volume < 0:
        raise ValueError("終値は円建ての文字列、出来高は0以上の株数で指定してください。")
    try:
        price = Decimal(raw_price)
        if not price.is_finite() or price <= 0:
            raise ValueError
    except (DecimalException, ValueError):
        raise ValueError("終値は正の有限な価格で指定してください。") from None
    return price, volume


def discover(data):
    if not isinstance(data, dict) or type(data.get("synthetic")) is not bool:
        raise ValueError("入力には synthetic（true または false）が必要です。")
    as_of = timestamp(data.get("as_of"), "判断時刻")
    policy = data.get("price_volume_policy")
    if not isinstance(policy, dict):
        raise ValueError("price_volume_policy を指定してください。")
    baseline = calendar_date(policy.get("comparison_date"), "比較日")
    signal = calendar_date(policy.get("signal_date"), "候補を探す取引日")
    if not baseline < signal <= as_of.astimezone(JST).date():
        raise ValueError("比較日、候補を探す取引日、判断日の順に指定してください。")
    min_price, min_volume = (
        policy.get(key) for key in ("min_price_increase_bps", "min_volume_ratio_bps")
    )
    if type(min_price) is not int or min_price < 0 or type(min_volume) is not int or min_volume <= 0:
        raise ValueError("価格上昇率と出来高倍率の条件を整数で指定してください。")

    universe = data.get("universe")
    if not isinstance(universe, list) or not universe:
        raise ValueError("universe に対象銘柄を指定してください。")
    result = {
        key: data[key] for key in (
            "synthetic", "as_of", "order_size_policy", "earnings_window_policy", "estimated_loss_policy",
        ) if key in data
    }
    candidates, checks, codes = [], [], set()
    for row in universe:
        if not isinstance(row, dict):
            raise ValueError("対象銘柄はオブジェクトで指定してください。")
        code = row.get("code")
        if not isinstance(code, str) or not code.strip() or code in codes:
            raise ValueError("対象銘柄には重複のない銘柄コードが必要です。")
        codes.add(code)
        bars = available_bars(row, (baseline, signal), as_of)
        if len(bars) != 2:
            checks.append({
                "code": code, "status": "insufficient_data", "reasons": ["missing_daily_bar"],
                "available_dates": [bar["session_date"] for bar in bars],
            })
            continue

        previous, current = bars
        prior_close, prior_volume = bar_values(previous)
        close, volume = bar_values(current)
        chart = [bar["evidence"] for bar in bars]
        validate_input({"synthetic": data["synthetic"], "as_of": data["as_of"],
                        "candidates": [{"code": code, "evidence": chart}]})
        if not prior_volume or not volume:
            checks.append({
                "code": code, "status": "insufficient_data", "reasons": ["no_reported_trades"],
                "evidence_ids": [item["id"] for item in chart],
            })
            continue
        reasons = []
        if (close - prior_close) * 10000 < prior_close * min_price:
            reasons.append("price_increase_below_minimum")
        if volume * 10000 < prior_volume * min_volume:
            reasons.append("volume_ratio_below_minimum")
        checks.append({
            "code": code,
            "status": "excluded" if reasons else "selected",
            "reasons": reasons or ["price_and_volume_thresholds_met"],
            "price_change_pct": f"{(close - prior_close) / prior_close * 100:.2f}",
            "volume_ratio": f"{Decimal(volume) / prior_volume:.2f}",
            "evidence_ids": [item["id"] for item in chart],
        })
        if reasons:
            continue

        extra = row.get("evidence", [])
        if not isinstance(extra, list) or any(not isinstance(item, dict) for item in extra):
            raise ValueError("追加資料はオブジェクトの配列で指定してください。")
        visible = [
            item for item in extra
            if timestamp(item.get("available_at"), "追加資料の利用可能時刻") <= as_of
        ]
        candidate = {key: row[key] for key in ("code", "name", "earnings_events", "stop_price_yen") if key in row}
        candidate["evidence"] = chart + visible
        candidate["reference_price"] = {"yen": str(close), "evidence_id": chart[1]["id"]}
        candidates.append(candidate)

    result.update(candidates=candidates, price_volume_discovery={"policy": policy, "checks": checks})
    if candidates:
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
    except (OSError, ValueError, DecimalException) as error:
        print(f"実行エラー　{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
