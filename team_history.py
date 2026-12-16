"""過去の上場一覧と日足だけで研究候補を復元する。将来の騰落率は計算しない。"""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
from dataclasses import asdict
from datetime import date
import hashlib
from pathlib import Path

from earnings_study import read
import light_day
from light_roster import read_snapshot
import light_study
from light_windows import root_dir
from swing.bars import readjust
from swing.daily import plan_day
from swing.forward import digest
from swing.materials import MaterialParams
from swing.record_store import save_once
from swing.screen import ScreenParams
from swing.universe import stock_codes
import team_exchange
from team_inputs import private_folder
from team_review import Budget
from team_signals import prepare

WINDOW = 100
STEP = 5
PERIODS = (1, 5, 20)
PRIMARY = 5
CAP = 5
BUDGET = Budget(300000, 2.0, 2, 3)
MODELS = ("gpt-6.2-sol", "gpt-6.3-astra")
MAX_REQUESTS = 22


def protocol():
    return dict(version=1, study="retrospective_prices_only", history=light_day.HISTORY,
                window=WINDOW, step=STEP, cap=CAP, screen=asdict(ScreenParams()),
                indicators=asdict(MaterialParams()), budget=asdict(BUDGET),
                models=list(MODELS), daily_limit=MAX_REQUESTS, statuses=["追跡", "支持を維持"],
                horizons=list(PERIODS), primary=PRIMARY, benchmark=light_day.BENCHMARK_CODE,
                start="next_open", end="session_close", weights="equal_within_day_then_equal_days",
                earnings=False, orders=False, costs=False, dividends=False, schedule="unknown",
                roles_b=["bear", "risk"], controls=["facts", "facts_reversed", "debate", "debate_reversed"])


def origins(days):
    if (len(days) != light_day.HISTORY or days != sorted(set(days))
            or any(date.fromisoformat(d).isoformat() != d for d in days)):
        raise ValueError("照合した営業日の範囲が不正です")
    return days[WINDOW-1:len(days)-max(PERIODS):STEP]


def files(root, day):
    master = root / "master" / (day + ".json")
    if not master.exists():
        master = root / "roster" / master.name
    return master, root / "bars" / master.name


def verified(root, asof):
    audit, coverage, audit_sha = light_study.inputs(root, asof)
    dates = sorted(p.stem for p in (root / "bars").glob("*.json") if audit["start"] <= p.stem <= asof)
    origins(dates)
    if dates[0] != audit["start"] or dates[-1] != asof:
        raise ValueError("日足の日付が一致しません")
    master, quotes = hashlib.sha256(), hashlib.sha256()
    hashes = {}
    for d in reversed(dates):
        roster, prices = files(root, d)
        a, b = hashlib.sha256(roster.read_bytes()).digest(), hashlib.sha256(prices.read_bytes()).digest()
        master.update(a)
        quotes.update(b)
        hashes[d] = (a, b)
    if (master.hexdigest() != audit["roster_sha256"] or quotes.hexdigest() != coverage["prices_sha256"]
            or hashes[asof][0].hex() != coverage["master_sha256"]):
        raise ValueError("照合後に上場一覧または日足が変わりました")
    return dates, hashes, audit_sha


def one_day(root, day, check):
    roster, prices = files(root, day)
    master, a = read_snapshot(roster, day)
    bars, b = read_snapshot(prices, day)
    if (a, b) != check:
        raise ValueError("検証後に資料が変わりました")
    listing = light_day.index_rows(master["rows"], day)
    codes = stock_codes(master["rows"])
    quotes = light_day.index_rows(bars["rows"], day)
    if not codes or not codes <= quotes.keys() or light_day.BENCHMARK_CODE in codes:
        raise ValueError("当日の株式上場一覧と日足を照合できません")
    return listing, codes, quotes


def history_series(rolling, codes, days):
    result = {}
    if len(days) != WINDOW:
        raise ValueError("日足の期間が不足しています")
    for code in sorted(codes):
        series = rolling.get(code, ())
        if len(series) != WINDOW or series[0].date != days[0]:
            continue
        if [b.date for b in series] != days or any(b.code != code for b in series):
            raise ValueError("候補の日付または銘柄が一致しません")
        result[code] = readjust(series)
    return result


def candidate_rows(market, names, day, start):
    # 取引終了時点という仮定。端末で実際に受信した時刻ではない。
    at = day + "T15:30:00+09:00"
    selection = plan_day(market, day, cap=CAP, decision_time=at)
    rows = {}
    for label, code in selection.labels.items():
        parts = [dict(label=label, role=t.ai, status="prepared", decision_time=at,
                      materials=[asdict(m) for m in t.materials]) for t in selection.tasks if t.code == code]
        parts += [dict(label=label, role=role, status="held", reason="insufficient",
                       decision_time=at, materials=[]) for role in ("fundamental", "news")]
        research = prepare(label, day, at, parts, market[code], "予定未確認", BUDGET)
        rows[label] = dict(code=code, name=names[code].get("CoName") or "社名未確認", research=research)
    check = team_exchange.public_cases(rows, include_flat=True)
    for case in check.values():
        if (case["gate"] != "unknown_schedule" or set(case["missing"]) != {"fundamental", "news"}
                or any(key[0] not in "TBR" for key in case["signs"])):
            raise ValueError("価格だけの比較に別の情報が含まれています")
    return dict(date=day, start=start, continuous=len(market),
                candidates=len(selection.record.candidates), rows=rows)


def restore(root, asof):
    days, hashes, audit_sha = verified(root, asof)
    selected = origins(days)
    rolling = defaultdict(lambda: deque(maxlen=WINDOW))
    packets = {}
    for index, day in enumerate(days[:days.index(selected[-1]) + 1]):
        listing, stocks, prices = one_day(root, day, hashes[day])
        for code in stocks:
            bar = light_day.checked_bar(prices[code])
            if bar is not None:
                rolling[code].append(bar)
        if day not in selected:
            continue
        prior = days[index-WINDOW+1:index+1]
        market = history_series(rolling, stocks, prior)
        packets[day] = candidate_rows(market, listing, day, prior[0])
        del market
    return dict(date=asof, settings=protocol(), audit_sha=audit_sha, calendar=days, packets=packets)


def freeze(root, folder, asof, *, save=False):
    source = restore(root, asof)
    file = folder / "history" / (asof + ".json")
    data = dict(source, checksum=digest(source))
    if save:
        save_once(file.parent, asof, data, indent=2)
    if not file.exists() or digest(read(file)) != digest(data):
        raise ValueError("対象日、入力または試験条件が登録と一致しません")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--freeze", action="store_true")
    choice.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    result = freeze(root_dir(), private_folder(args.folder), args.as_of.isoformat(), save=args.freeze)
    codes = []
    for d, item in result["packets"].items():
        print(d, "連続", item["continuous"], "一次候補", item["candidates"], "資料", len(item["rows"]))
        codes.extend(v["code"] for v in item["rows"].values())
    print("延べ", len(codes), "実数", len(set(codes)), "過去の日足のみ。AI・発注・後日の集計なし")


if __name__ == "__main__":
    main()
