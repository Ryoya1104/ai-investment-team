"""判定日までの25日と上位候補の固定資料から、検査する条件を復元する。"""
import argparse
from collections import defaultdict, deque
from datetime import date
from pathlib import Path
from statistics import fmean

from earnings_study import read
import light_day
from session_prices import BASE, checked, lock
from swing.bars import Bar, readjust
from swing.forward import digest
import team_history
from team_inputs import private_folder

BENCH = light_day.BENCHMARK_CODE
CUTOFF = "2026-01-01"
NAMES = {
    "B1": "終値で60日高値を更新", "B2": "出来高が直前20日平均超",
    "B3": "当日の値幅の上半分で引け", "T4": "75日線が20日前より上向き",
    "T5": "上昇日の平均出来高が他の日を上回る", "R1": "安値で前日の25日線に触れ、終値で回復",
    "R2": "5日前より上昇", "F1": "前年同期比で増収", "F2": "前年同期比で営業増益",
    "F3": "営業キャッシュフローが正", "growth": "増収かつ営業増益",
    "earn": "決算まで8暦日以上", "score": "候補スコア6以上", "risk": "指値から初期損切りまで3%以内",
    "value": "当日売買代金1億円以上", "ma": "終値が25日平均の103%以下",
    "day": "当日騰落率が＋2%以下", "market": "基準ETFが25日平均超",
    "market5": "基準ETFが5日前より上昇", "relative": "5日騰落率が基準ETF超",
}
UNITS = {"score":"候補スコア", "rank":"審査順位", "earn":"決算までの暦日",
         "risk":"初期損切り幅（%）", "price":"指値（円）", "value":"売買代金（百万円）",
         "ma":"25日平均からの乖離（%）", "day":"当日騰落率（%）", "five":"5日騰落率（%）",
         "market":"基準ETFの25日平均からの乖離（%）", "market5":"基準ETFの5日騰落率（%）",
         "relative":"5日騰落率の差（ポイント）", "volume":"出来高の20日平均比（倍）",
         "range":"当日高安差の終値比（%）"}


def ratios(history, days):
    if len(days) != 25 or [b.date for b in history] != days or len({b.code for b in history}) != 1:
        raise ValueError("判定日までの連続25日が必要です")
    bars = readjust(history)
    end = bars[-1]
    mean = fmean(b.ac for b in bars)
    return dict(ma=100*(end.c-mean)/mean, five=100*(end.c-bars[-6].ac)/bars[-6].ac,
                day=100*(end.c-bars[-2].ac)/bars[-2].ac, value=end.value/1e6,
                volume=end.volume/fmean(b.av for b in bars[-21:-1]), range=100*(end.h-end.l)/end.c)


def observation(d, row, signs, stock, market):
    limit, stop = (row["screen"][k] for k in ("limit","stop"))
    if not row["published"] < d < row["scheduled"] or not 0 < stop < limit:
        raise ValueError("決算の公表時点または指値を確認してください")
    n = (date.fromisoformat(row["scheduled"])-date.fromisoformat(d)).days
    risk = 100*(limit-stop)/limit
    values = dict(stock, score=row["score"], rank=row["rank"], price=limit, earn=n, risk=risk,
                  market=market["ma"], market5=market["five"], relative=stock["five"]-market["five"])
    checks = {k:signs[k] == 1 if k in signs else None for k in list(NAMES)[:10]}
    pair = [checks["F1"], checks["F2"]]
    checks.update(growth=all(pair) if None not in pair else None, earn=n >= 8, score=row["score"] >= 6,
                  risk=risk <= 3, value=stock["value"] >= 100, ma=stock["ma"] <= 3, day=stock["day"] <= 2,
                  market=market["ma"] > 0, market5=market["five"] > 0, relative=values["relative"] > 0)
    if checks.keys() != NAMES.keys() or values.keys() != UNITS.keys():
        raise ValueError("判定条件または観測の不足")
    return dict(checks=checks, values=values)


def build(folder, work):
    pool, prices = checked(work/"pool.json"), checked(work/"prices.json")
    if digest(prices) != pool["prices"]:
        raise ValueError("母集団の日足と照合できません")
    spec = read(folder/"plan"/(BASE+".json"))
    audit = read(folder/"audit"/(BASE+".json"))
    if audit.pop("checksum") != digest(audit) or audit["plan"] != digest(spec):
        raise ValueError("日足の保管記録が不一致です")
    calendar = pool["calendar"]
    start = spec["calendar"].index(calendar[0])
    days = spec["calendar"][start-24:] + [d for d in calendar if d > BASE]
    if days[24:] != calendar or sorted(set(days)) != days:
        raise ValueError("判定日または準備期間の不一致")
    required = defaultdict(set)
    for i, d in enumerate(calendar):
        for t in days[i:i+25]:
            required[t].update(r["code"] for r in pool["periods"][d])
            required[t].add(BENCH)
    rolling = defaultdict(lambda: deque(maxlen=25))
    output = {}
    for index, d in enumerate(days):
        if d <= BASE:
            path = team_history.files(folder/"cache", d)[1]
            snapshot, checksum = team_history.read_snapshot(path, d)
            if checksum.hex() != audit["days"][d][1]:
                raise ValueError("日足の変更を検出しました")
            quotes = light_day.index_rows([x for x in snapshot["rows"] if x["Code"] in required[d]], d)
            bars = {code:light_day.checked_bar(quotes[code]) for code in required[d]}
        else:
            bars = {code:Bar(**prices["prices"][d][code]) for code in required[d]}
        for code, bar in bars.items():
            if not bar or bar.code != code or bar.date != d:
                raise ValueError("対象の日足に欠測があります")
            rolling[code].append(bar)
        if index < 24:
            continue
        window = days[index-24:index+1]
        market = ratios(rolling[BENCH], window)
        features = output[d] = {}
        for row in pool["periods"][d]:
            code = row["code"]
            if vars(bars[code]) != prices["prices"][d][code]:
                raise ValueError("審査時の日足が異なります")
            signs = pool["cases"][row["evidence"]]["signs"]
            features[code] = observation(d, row, signs, ratios(rolling[code], window), market)
    lock(work/"entry-features.json", dict(source=digest(pool), names=NAMES, rows=output))
    print("営業日", len(output), "延べ候補", sum(map(len,output.values())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(private_folder(args.folder), private_folder(args.out))
