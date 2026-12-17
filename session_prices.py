"""月初用の検査済み日足と不足期間の公開履歴から全営業日の一次候補を作る。"""
import argparse
from collections import defaultdict, deque
import csv
from dataclasses import asdict
from datetime import date
import gzip
import hashlib
import json
from pathlib import Path

import light_day
import light_study
from light_windows import root_dir
from swing.bars import readjust
from swing.forward import digest
from swing.jquants import business_days
from swing.materials import MATERIALS
from swing.screen import ScreenParams, screen_day
from swing.universe import stock_codes
import team_history
from team_inputs import private_folder
import team_monthly
import team_review
import team_signals

START = "2025-04-01"
BASE = "2026-12-16"
PARAMS = ScreenParams()
BUDGET = team_review.Budget(300000, 2, 1, 3)


def lock(path, value):
    packet = dict(checksum=digest(value), content=value)
    if path.exists():
        if checked(path) != value:
            raise ValueError("既存の実験記録が異なります")
    else:
        temp = path.with_suffix(".partial")
        temp.write_text(json.dumps(packet, ensure_ascii=False, allow_nan=False), encoding="utf8")
        temp.replace(path)


def checked(path):
    raw = json.loads(path.read_text(encoding="utf8"))
    if raw["checksum"] != digest(raw["content"]):
        raise ValueError("固定した実験資料に差があります")
    return raw["content"]


def csv_rows(path):
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def warmup(bulk, days):
    lookup = set(days)
    for month in sorted({d[:7].replace("-", "") for d in days}):
        groups = []
        for prefix in ("equities_master", "equities_bars_daily"):
            rows = defaultdict(list)
            for item in csv_rows(bulk/f"{prefix}_{month}.csv.gz"):
                if item["Date"] in lookup:
                    rows[item["Date"]].append({k:v or None for k,v in item.items()})
            groups.append(rows)
        for d in sorted(set(groups[0]) | set(groups[1])):
            listing, quotes = (light_day.index_rows(group[d], d) for group in groups)
            yield d, (listing, stock_codes(listing.values()), quotes)


def candidates(rolling, stocks, listing, start):
    result, usable = {}, 0
    for code in sorted(stocks):
        values = rolling[code]
        if len(values) != light_day.HISTORY or values[0].date != start:
            continue
        usable += 1
        latest = values[-1]
        if latest.c < PARAMS.min_price or latest.c*PARAMS.lot > PARAMS.capital_yen:
            continue
        bars = list(values)
        if any(b.factor != 1 for b in bars):
            bars = readjust(bars)
        i = len(bars)-1
        if not screen_day(bars, i, PARAMS) or screen_day(bars, i-1, PARAMS):
            continue
        gate = team_review.price_screen(bars, BUDGET)
        item = result[code] = dict(name=listing[code]["CoName"], screen=gate)
        if gate["status"] != "passed":
            continue
        at = latest.date+"T20:15:00+09:00"
        parts = [dict(label="S01", role=k, decision_time=at, status="prepared",
                      materials=[asdict(m) for m in make(bars, i)]) for k, make in MATERIALS.items()]
        parts += [dict(label="S01", role=k, decision_time=at, status="held",
                       reason="insufficient", materials=[]) for k in ("fundamental", "news")]
        item["signs"] = team_signals.prepare("S01", latest.date, at, parts, bars, "予定未確認", BUDGET)["signals"]
    return result, usable


def scan(folder, work, end):
    bulk = work/"bulk"
    spec = json.loads((folder/"plan"/(BASE+".json")).read_text(encoding="utf8"))
    _, hashes = team_monthly.verified(folder, spec)
    live = root_dir()
    extra, extra_hashes, _ = team_history.verified(live, end)
    if BASE not in extra:
        raise ValueError("保存期間の接続を確認してください")
    head = business_days(json.loads((bulk/"catalog.json").read_text())["calendar"])
    days = sorted(set(head+spec["calendar"]+[d for d in extra if d>BASE]))
    if (days[-1] != end or days.index(START) < light_day.HISTORY-1 or
            [d for d in days if spec["calendar"][0]<=d<=BASE] != spec["calendar"]):
        raise ValueError("営業日または開始時点の履歴が不正です")
    days = days[days.index(START)-light_day.HISTORY+1:]
    warm = iter(warmup(bulk, [d for d in days if d < spec["calendar"][0]]))
    history = defaultdict(lambda:deque(maxlen=light_day.HISTORY))
    prices, packets, watch = {}, {}, {}
    for index, d in enumerate(days):
        if d < spec["calendar"][0]:
            when, (listing, stocks, quotes) = next(warm)
            if d != when:
                raise ValueError("期間冒頭のデータが欠落しています")
        elif d <= BASE:
            listing, stocks, quotes = team_history.one_day(folder/"cache", d, hashes[d])
        else:
            listing, stocks, quotes = team_history.one_day(live, d, extra_hashes[d])
        if not stocks or not stocks <= quotes.keys():
            raise ValueError("株式の価格行が欠落しています")
        bars = {}
        for code in stocks | {light_day.BENCHMARK_CODE}:
            bar = light_day.checked_bar(quotes[code])
            if bar:
                history[code].append(bar)
                bars[code] = bar
        if d < START:
            continue
        found, usable = candidates(history, stocks, listing, days[index-light_day.HISTORY+1])
        packets[d] = dict(stocks=len(stocks), usable=usable, candidates=found)
        watch.update({k:index for k in found})
        watch = {k:v for k,v in watch.items() if index-v<=20}
        prices[d] = {code:vars(bars[code]) for code in set(watch) | {light_day.BENCHMARK_CODE} if code in bars}
        if len(packets)%50 == 0:
            print("scan",d,len(packets),flush=True)
    warm_hashes = {f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in bulk.glob("equities*.csv.gz")}
    data = dict(first=START, end=end, history=light_day.HISTORY, warm=warm_hashes, params=asdict(PARAMS),
                packets=packets, prices=prices)
    lock(work/"prices.json", data)
    print("sessions",len(packets),"candidates",sum(len(x["candidates"]) for x in packets.values()))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--end",type=date.fromisoformat,required=True)
    args=parser.parse_args()
    scan(private_folder(args.folder),private_folder(args.out),args.end.isoformat())
