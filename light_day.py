"""J-Quants V2 の株価を一日単位で取得し、研究用の資料を作る。AI・証券口座には接続しない。"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError

from swing.backtest import BENCHMARK_CODE
from swing.bars import bar_from_jquants, group_by_code
from swing.jquants import JQuantsClient, business_days
from swing.local_day import JST, prepare, save
from swing.record_store import save_once
from swing.synthetic import make_market
from swing.universe import stock_codes

HISTORY = 150
LOOKBACK = 250
FIELDS = ("O", "H", "L", "C", "Vo", "Va")


class HistoryShortfall(ValueError):
    """各日の検査を通過したが、全期間の連続性が不足した。"""


def sessions(rows, today):
    expected = {(today - timedelta(days=i)).isoformat() for i in range(LOOKBACK)}
    if (len(rows) != len(expected) or {row["Date"] for row in rows} != expected
            or any(str(row["HolDiv"]) not in {"0", "1", "2", "3"} for row in rows)):
        raise ValueError("取引カレンダーの日付・休日区分が不正です")
    days = business_days(rows)
    if len(days) < HISTORY:
        raise ValueError("営業日が不足しています")
    return days[-HISTORY:] if days[-1] == today.isoformat() else []


def index_rows(rows, day):
    result = {}
    for row in rows:
        code = row["Code"]
        if (row["Date"] != day or not isinstance(code, str)
                or not re.fullmatch("[0-9A-Z]{5}", code) or code in result):
            raise ValueError(f"{day} 日付・コード・重複を確認してください")
        result[code] = row
    if BENCHMARK_CODE not in result:
        raise ValueError(f"{day} 比較ETFを含むデータが届いていません")
    return result


def checked_bar(row):
    values = [row[k] for k in FIELDS]
    if all(v is None for v in values):
        return None  # 約定なし。連続した履歴を必要とする今回の研究から外す
    numbers = values + [row["AdjFactor"]]
    if any(isinstance(v, bool) or v is None or not math.isfinite(float(v)) or float(v) <= 0
           for v in numbers):
        raise ValueError(f"{row['Date']} 日足の数値または分割係数が不正です")
    if float(row["AdjFactor"]) != 1 and not row.get("ExRT"):
        raise ValueError(f"{row['Date']} 調整日の権利落種類が未確認です")
    b = bar_from_jquants(row)
    if (not b or not b.l <= min(b.o, b.c) <= max(b.o, b.c) <= b.h
            or not b.l * b.volume - 1 <= b.value <= b.h * b.volume + 1):
        raise ValueError(f"{row['Date']} 価格・出来高・売買代金が不整合です")
    return b


def daily_slice(client, root, day, target, codes, digest):
    folder = root / "bars"
    path = folder / f"{day}.json"
    cached = path.exists()
    if cached:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        if snapshot["date"] != day:
            raise ValueError("保存済みの日付が不一致です")
        rows = snapshot["rows"]
    else:
        rows = client._get("/equities/bars/daily", {"date": day})
    indexed = index_rows(rows, day)
    missing = sorted(codes - indexed.keys())
    if day == target and missing:
        raise ValueError(f"当日の日足が一部届いていません。行欠落 {len(missing)}件、先頭 {missing[0]}")
    active = {}
    for code, row in indexed.items():
        bar = checked_bar(row)
        if code in codes and bar:
            active[code] = bar
    empty = sorted((codes & indexed.keys()) - active.keys())
    if BENCHMARK_CODE not in active or len(active) < len(codes) * 0.9:
        raise ValueError(f"{day} 比較ETFまたは日足が不足しています。"
                         f"空行 {len(empty)}件、行なし {len(missing)}件")
    if not cached:
        save_once(folder, day, {"date": day, "rows": rows}, indent=None)
    digest.update(hashlib.sha256(path.read_bytes()).digest())
    return active, empty, missing


def collect(client, root, *, clock, min_stocks=1000, target_date=None, calendar=None):
    now = clock().astimezone(JST)
    today = target_date or now.date()
    if today > now.date():
        raise ValueError("未来の日足は取得できません")
    day = today.isoformat()
    start = (today - timedelta(days=LOOKBACK - 1)).isoformat()
    if calendar is None:
        calendar = client._get("/markets/calendar", {"from": start, "to": day})
    else:
        calendar = [row for row in calendar if start <= row["Date"] <= day]
    days = sessions(calendar, today)
    if not days:
        return None
    if today == now.date() and (now.hour, now.minute) < (16, 30):
        raise ValueError("日足の更新予定時刻前です")
    master = client._get("/equities/master", {"date": day})
    index_rows(master, day)
    if any(not row.get("MktNm") for row in master):
        raise ValueError("市場区分がありません")
    codes = stock_codes(master)
    if len(codes) < min_stocks or BENCHMARK_CODE in codes:
        raise ValueError("当日の上場銘柄一覧を確認してください")
    codes.add(BENCHMARK_CODE)
    complete = codes.copy()
    digest = hashlib.sha256()
    bars = []
    gaps = {}
    master_rows = sorted(master, key=lambda row: row["Code"])
    # 当日が未配信なら履歴の大量取得に進まない。
    for d in reversed(days):
        quotes, empty, missing = daily_slice(client, root, d, day, codes, digest)
        if d == day:
            master_path = save_once(root / "master", day, {"date": day, "rows": master_rows}, indent=None)
        if empty or missing:
            gaps[d] = {"no_trade": empty, "absent": missing}
        complete.intersection_update(quotes)
        bars.extend(quotes.values())
    master_sha = hashlib.sha256(master_path.read_bytes()).hexdigest()
    coverage = dict(date=day, expected=len(codes), usable=len(complete), gaps=gaps,
                    master_sha256=master_sha, prices_sha256=digest.hexdigest())
    save_once(root / "coverage", day, coverage, indent=None)
    if len(complete) < 0.9 * len(codes):
        raise HistoryShortfall(f"連続した日足のある銘柄が不足しています（{len(complete)}/{len(codes)}）。"
                               f"coverage/{day}.json で空行と行なしを確認してください")
    market = group_by_code(b for b in bars if b.code in complete)
    result = prepare(market, day, len(codes))
    result.update(source="jquants-v2", history_start=days[0], sessions=len(days),
                  prices_sha256=digest.hexdigest(), master_sha256=master_sha,
                  excluded=sorted(codes - complete))
    if clock().astimezone(JST).date() != now.date():
        raise ValueError("取得中に日付が変わりました")
    save(root, result)
    return result


class Demo:
    """V2と同じ入力経路を架空データで確認する。"""
    def __init__(self):
        self.market = make_market(n_days=HISTORY, seed=5)
        self.dates = {b.date: i for i, b in enumerate(self.market[BENCHMARK_CODE])}
        self.now = datetime.fromisoformat(max(self.dates) + "T17:00:00+09:00")

    def _get(self, path, params):
        if path == "/markets/calendar":
            start = datetime.fromisoformat(params["from"])
            return [dict(Date=(start + timedelta(days=i)).date().isoformat(),
                         HolDiv=str(int((start + timedelta(days=i)).weekday() < 5)))
                    for i in range(LOOKBACK)]
        day = params["date"]
        if path == "/equities/master":
            return [dict(Date=day, Code=c, MktNm="その他" if c == BENCHMARK_CODE else "プライム")
                    for c in self.market]
        if path != "/equities/bars/daily":
            raise ValueError("想定外の取得先です")
        bars = (series[self.dates[day]] for series in self.market.values())
        return [dict(Date=day, Code=b.code, O=b.o, H=b.h, L=b.l, C=b.c,
                     Vo=b.volume, Va=b.value, AdjFactor=b.factor) for b in bars]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--today", action="store_true")
    args = parser.parse_args(argv)
    if args.demo:
        demo = Demo()
        with tempfile.TemporaryDirectory() as tmp:
            result = collect(demo, Path(tmp), clock=lambda: demo.now, min_stocks=30)
        print("架空データで確認。保存なし")
    else:
        if not os.environ.get("JQUANTS_API_KEY"):
            parser.error("JQUANTS_API_KEY が未設定です。通信は行っていません")
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Autovest" / "jquants-light"
        try:
            result = collect(JQuantsClient(interval_sec=1.3), root, clock=lambda: datetime.now(JST))
        except HTTPError as exc:
            parser.error(f"J-Quants HTTP {exc.code}。接続状況と利用枠を確認してください")
        except (TypeError, KeyError, OSError, RuntimeError, OverflowError) as exc:
            parser.error(f"通信・利用権限・データ形式・保存先を確認してください ({type(exc).__name__})")
        except ValueError as exc:
            parser.error(str(exc))
        if result is None:
            print("休場日です")
            return
        print(root / "research" / (result["date"] + ".json"))
    print(f"{result['date']} 日足 {result['usable']}/{result['expected']}銘柄（比較ETF含む）"
          f" 候補 {len(result['record']['candidates'])}件、資料 {len(result['tasks'])}件。AI呼び出し・注文なし")


if __name__ == "__main__":
    main()
