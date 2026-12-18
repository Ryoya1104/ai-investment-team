"""固定方式と相場切替について、当時の決算予定と後から分かった開示時刻を分ける。"""
import argparse
from datetime import date, datetime
import json
from math import isclose
from pathlib import Path

import light_history
import light_results
from paper_book import RULES, moment
from session_inputs import CUTOFF, load_reports, record
import session_stop_review as stops
from swing.forward import JST
from team_inputs import private_folder
import team_monthly_dates as dates
from team_monthly_filings import published

GROUPS = ("overnight", "session", "before_entry", "none", "not_filled")


def cutoff(day):
    return datetime.combine(date.fromisoformat(day), CUTOFF, JST)


def schedule(day, code, reports, plans, received):
    light_history.validate(reports, code, datetime.fromisoformat(received))
    visible = [r for r in reports if published(r) <= cutoff(day)]
    summary = dict(light_results.summarize(visible), code=code)
    result = dates.calendar(day, code, summary, record(code, plans, received), cutoff_time=CUTOFF)
    known = result["next"]
    if (known is None or known["PubDate"] >= day
            or (date.fromisoformat(known["SchDate"]) - date.fromisoformat(day)).days <= RULES["earnings_days"]):
        raise ValueError("注文時の決算予定を再現できません")
    return known


def events(order, days, reports):
    if not order.get("fill"):
        return []
    start = days.index(order["fill"])
    end = days.index(order.get("sold", days[-1]))
    # 寄り付き決済だけは場中の開示が売却後だと分かる。
    until = (moment(days[end], 9) if order.get("state") == "寄り付きで模擬売り"
             else moment(days[end], 15, 30))
    result = []
    periods = set()
    for row in sorted(reports, key=light_results.release):
        if "FinancialStatements" not in row["DocType"]:
            continue
        when = published(row)
        if when >= until:
            break
        light_results.check_period(row)
        period = row["CurPerEn"]
        repeated = period in periods
        periods.add(period)
        if when <= cutoff(order["signal"]):
            continue
        if when < moment(days[start], 9):
            timing = "before_entry"
        elif any(moment(days[i-1], 15, 30) <= when < moment(days[i], 9) for i in range(start+1, end+1)):
            timing = "overnight"
        else:
            # 日足では購入・売却と場中発表の順序を確定できない。
            timing = "session"
        result.append(dict(timing=timing, at=when.isoformat(), period=period,
                           quarter=row["CurPerType"], repeat_period=repeated))
    return result


def describe(pool, account, reports, plans, received):
    orders = []
    days = pool["calendar"]
    for order in account["orders"]:
        code, day = order["code"], order["signal"]
        firm, = [f for f in pool["periods"][day] if f["code"] == code]
        known = schedule(day, code, reports[code], plans[code], received)
        if (known["PubDate"], known["SchDate"]) != (firm["published"], firm["scheduled"]):
            raise ValueError("当初の予定日・公表日と照合できません")
        items = events(order, days, reports[code])
        group, overlap = "not_filled", None
        if order.get("fill"):
            overlap = order["fill"] <= known["SchDate"] <= order.get("sold", days[-1])
            timings = {r["timing"] for r in items}
            group = next((g for g in GROUPS if g in timings), "none")
        orders.append(dict(order, plan=known, scheduled_in_window=overlap,
                           disclosures=items, group=group))
    groups = {}
    for name in GROUPS:
        rows = [o for o in orders if o["group"] == name]
        closed = [o for o in rows if "sold" in o]
        groups[name] = dict(submitted=len(rows), closed=len(closed),
                            losses=sum(o["pnl"] < 0 for o in closed),
                            realized=round(sum(o["pnl"] for o in closed), 5),
                            shortfall_yen=round(sum(o["shortfall_yen"] or 0 for o in rows), 5),
                            over_budget=sum(o["over_budget"] is True for o in rows))
    for key in ("submitted", "closed", "realized", "shortfall_yen", "over_budget"):
        if not isclose(sum(g[key] for g in groups.values()), account[key], abs_tol=1e-5):
            raise ValueError("決算開示の分類と口座の内訳が一致しません")
    return dict(account, orders=orders, groups=groups)


def run(work):
    pool, prices, saved, stamp = stops.load(work)
    reports, plans, received, sha = load_reports(work, prices)
    if sha != pool["archive"]:
        raise ValueError("当初と同じ決算資料が必要です")
    output = dict(stage="retrospective", source=stamp, archive=sha, model_calls=0)
    for name in ("value", "switch"):
        account = stops.audit(pool, prices["prices"], saved[name])
        output[name] = describe(pool, account, reports, plans, received)
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="既存の全営業日試算の保存先")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(run(private_folder(args.out)), ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, KeyError, OSError, TypeError, IndexError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
