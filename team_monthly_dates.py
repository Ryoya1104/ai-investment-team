"""月初の仮条件を、後日取得した予定のうち候補日前までの公表分で再検査する。"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import date, datetime, timedelta

import light_dates
import light_history
import light_windows
from swing.forward import digest, JST
import team_history
import team_monthly_filings as filings
import team_monthly_score as prices
from team_review import screen
from team_session import fixed

NEXT = {"1Q": "2Q", "2Q": "3Q", "3Q": "FY", "FY": "1Q"}
ENDPOINT = "/fins/earnings-date"
NAME = "calendar-review"


def plan(source, enriched, snapshot):
    base = filings.plan(source, snapshot)
    if (enriched["date"] != base["date"] or enriched["history"] != digest(source)
            or enriched["calendar"] != source["calendar"] or set(enriched["packets"]) != set(source["packets"])):
        raise ValueError("照合済みの決算履歴と候補日を確認してください")
    return dict(date=base["date"], source=digest(source), enriched=digest(enriched),
                codes=base["codes"], snapshot=snapshot, version=1, timezone=base["timezone"],
                cutoff=base["cutoff"], schedule="strictly_before_candidate_day", retrospective=True,
                next_quarter=NEXT, budget=asdict(team_history.BUDGET), orders=False, changes_priority=False)


def obtain(folder, archive, spec, clock, client=None, progress=None):
    def fetch(client, location, day, code, clock):
        return light_history.capture_code(client, location, day, code, clock,
                                          light_dates.DIRECTORY, ENDPOINT, light_dates.validate)
    return filings.obtain(folder, archive, spec, clock, client, progress=progress, storage=(light_dates.as_of, fetch))


def calendar(day, code, summary, history, *, cutoff_time=filings.CUTOFF):
    at = datetime.fromisoformat(history["received"])
    current = summary.get("current")
    if (history["code"] != code or summary["code"] != code or history["status"] not in ("observed", "empty")
            or at.tzinfo is None or at.astimezone(JST).date() < date.fromisoformat(day)
            or current and filings.published(current) > datetime.combine(date.fromisoformat(day), cutoff_time, JST)):
        raise ValueError("当時の会社・直近実績と発表予定の履歴が一致しません")
    rows = history["rows"]
    if history["status"] == "observed":
        light_dates.validate(rows, code, at)
    elif rows:
        raise ValueError("履歴なしの回答に予定があります")
    # J-Quantsの予定は公表時刻不明。当日の公表は当日引けの判断に混ぜない。
    visible = [r for r in rows if r["PubDate"] < day]
    prev = (date.fromisoformat(day)-timedelta(days=1)).isoformat()
    plans = light_dates.estimate(visible, current, prev, day)
    result = dict(status="empty" if not rows else "no_upcoming", as_of=prev, available=len(visible),
                  same_day=sum(r["PubDate"] == day for r in rows), received=history["received"], next=None)
    if plans["undecided"]:
        return dict(result, status="undecided", undecided=plans["undecided"])
    if not plans["upcoming"]:
        return result
    candidate = plans["upcoming"][0]
    if (current is None or NEXT.get(current["CurPerType"]) != candidate["FQName"]
            or light_dates.year_end(current["CurFYEn"]) != candidate["FYE"]
            or len([p for p in plans["upcoming"] if p["SchDate"] == candidate["SchDate"]]) != 1):
        return dict(result, status="period_unconfirmed", rejected=candidate)
    return dict(result, status="known", next=candidate)


def evaluate(source, enriched, spec, records, audit, market):
    if (spec != plan(source, enriched, spec["snapshot"]) or set(records) != set(spec["codes"])
            or source["calendar"] != sorted(set(source["calendar"]))):
        raise ValueError("当時の対象と履歴の照合が必要です")
    sessions = source["calendar"]
    sample = {}
    for day, packet in enriched["packets"].items():
        rows = packet["rows"]
        original = source["packets"][day]
        if (packet["date"] != day or set(rows) != set(original["rows"]) or set(rows) != set(packet["evidence"])):
            raise ValueError("同じ会社に同じ月初の決算資料を対応させてください")
        end = sessions.index(day)+1
        window = sessions[max(0, end-team_history.WINDOW):end]
        codes = [r["code"] for r in rows.values()]
        history = {c: [market[t][c] for t in window if c in market.get(t, {})] for c in codes}
        series = team_history.history_series(history, codes, window)
        if set(series) != set(codes):
            raise ValueError("仮条件の検査に必要な日足が不足しています")
        output = sample[day] = {}
        for label, row in rows.items():
            code = row["code"]
            old = original["rows"][label]
            if (old["code"] != code or old["name"] != row["name"]
                    or row["research"]["screen"] != {"status": "unknown_schedule"}
                    or old["research"]["screen"] != row["research"]["screen"]):
                raise ValueError("元の決算予定未確認の条件と一致しません")
            schedule = calendar(day, code, packet["evidence"][label]["summary"], records[code])
            when = date.fromisoformat(schedule["next"]["SchDate"]) if schedule["next"] else None
            check = screen(series[code], date.fromisoformat(day), when, team_history.BUDGET)
            output[label] = dict(code=code, name=row["name"], calendar=schedule, screen=check)
    rows = [r for group in sample.values() for r in group.values()]
    counts = dict(states=dict(Counter(r["calendar"]["status"] for r in rows)),
                  screens=dict(Counter(r["screen"]["status"] for r in rows)),
                  same_day=sum(r["calendar"]["same_day"] for r in rows),
                  active_dates=sum(any(x["screen"]["status"] == "passed" for x in company.values())
                                   for company in sample.values()))
    data = dict(date=spec["date"], spec=digest(spec), audit=audit, counts=counts, daily=sample,
                retrospective=True, orders=False, changes_priority=False)
    return dict(data, checksum=digest(data))


def inputs(args):
    folder, archive = filings.locations(args)
    original = filings.trials.load(folder, args.from_month, args.as_of, args.prior)
    stamp = args.snapshot.isoformat()
    source = original[0]
    enriched = filings.restore(folder/"publications", source, archive, stamp)
    return folder, archive, original, enriched, plan(source, enriched, stamp)


def restore(bundle, *, save=False, market=None):
    folder, archive, original, enriched, spec = bundle
    out = folder / NAME
    records, audit = obtain(out, archive, spec, lambda: datetime.now(JST))
    if market is None:
        market = prices.histories(folder, original[0], lookback=True)
    data = evaluate(original[0], enriched, spec, records, audit, market)
    fixed(out/"inputs", spec["date"], data, save)
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    filings.add_options(parser)
    mode = parser.add_mutually_exclusive_group(required=True)
    for action in ("inspect", "fetch", "save", "check"):
        mode.add_argument("--"+action, action="store_true")
    args = parser.parse_args(argv)
    bundle = inputs(args)
    folder, archive, _, enriched, spec = bundle
    total = len(spec["codes"])
    print("対象", len(enriched["packets"]), "日", total, "銘柄。研究用の仮条件", spec["budget"], flush=True)
    if args.inspect:
        return 0
    if args.fetch:
        client = light_windows.load_client()

        def progress(index):
            if index % 10 == 0 or index == total:
                print(index, "/", total, "照会", client.calls, flush=True)
        obtain(folder/NAME, archive, spec, lambda: datetime.now(JST), client, progress=progress)
    else:
        data = restore(bundle, save=args.save)
        print("前日までの公表を使用", data["counts"])
    print("後日取得の予定履歴による検査。優先の決定・モデル依頼・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
