"""決算の数値抽出と追加の文章判定を同一枠で事後比較する。"""
from __future__ import annotations

import argparse
import json
import math
import re
from datetime import date
from pathlib import Path
from statistics import mean
from urllib.parse import urlsplit

from swing.backtest import BENCHMARK_CODE
from swing.chart_units import restore
from swing.dividends import unique
from swing.forward import digest
from swing.record_store import save_once
from swing.rss import load_store, to5

HORIZONS = (5, 20)
BPS = 5


def parse_day(s):
    if not isinstance(s, str) or date.fromisoformat(s).isoformat() != s:
        raise ValueError("日付はYYYY-MM-DDで指定してください")
    return date.fromisoformat(s)


def required(row, key):
    v = row.get(key)
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"{key} がありません")
    return v.strip()


def validate(batch):
    if not isinstance(batch, dict) or not isinstance(batch.get("events"), list) or not batch["events"]:
        raise ValueError("開示資料がありません")
    reviewed = parse_day(batch["reviewed"])
    required(batch, "reviewer")
    seen, periods = set(), set()
    for r in batch["events"]:
        if not isinstance(r, dict):
            raise ValueError("決算行が不正です")
        code = required(r, "code")
        if not re.fullmatch("[0-9][0-9A-Z]{3}", code) or code != r["code"] or to5(code) == BENCHMARK_CODE:
            raise ValueError("銘柄コードを確認してください")
        end, release = parse_day(r["period_end"]), parse_day(r["release"])
        if not end <= release <= reviewed or type(r["months"]) is not int or r["months"] not in (3, 6, 9, 12):
            raise ValueError("対象期間または公表日が不正です")
        if (code, release) in seen or (code, end) in periods:
            raise ValueError("銘柄と公表日または対象期末が重複しています")
        seen.add((code, release))
        periods.add((code, end))
        for k in ("sales", "prior_sales", "op", "prior_op"):
            if type(r[k]) not in (int, float) or not math.isfinite(r[k]):
                raise ValueError("決算値が不正です")
        if min(r["sales"], r["prior_sales"]) <= 0:
            raise ValueError("比較可能な売上が必要です")
        link = urlsplit(required(r, "source"))
        if link.scheme != "https" or not link.hostname or link.username is not None:
            raise ValueError("開示資料のHTTPS URLが必要です")
        required(r, "section")
        required(r, "reason")
        if r["view"] not in ("keep", "avoid", "uncertain"):
            raise ValueError("判定が不正です")


def qualified(row):
    return row["sales"] > row["prior_sales"] and row["op"] > max(row["prior_op"], 0)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def lock(out, batch):
    validate(batch)
    folder = out / "inputs"
    day = batch["reviewed"]
    if any(p.stem != day for p in folder.glob("*.json")):
        raise ValueError("別の試験には新しいフォルダを使用してください")
    payload = dict(date=day, batch=batch, algorithm=digest(Path(__file__).read_text(encoding="utf-8")))
    return save_once(folder, day, dict(payload, fingerprint=digest(payload)), indent=2)


def price_index(market, code):
    index = {}
    for b in market.get(code, []):
        if b.code != code or b.date in index:
            raise ValueError("重複または不一致の日足があります")
        parse_day(b.date)
        index[b.date] = b
    return index


def outcome(series, days, bps):
    try:
        bars = [series[d] for d in days]
    except KeyError as exc:
        raise ValueError("日足が欠けています") from exc
    for b in bars:
        if not (all(math.isfinite(x) and x > 0 for x in (b.ao, b.ah, b.al, b.ac, b.volume))
                and b.al <= min(b.ao, b.ac) <= max(b.ao, b.ac) <= b.ah):
            raise ValueError("日足に無効な価格・出来高があります")
    ratio = bars[-1].ac / bars[0].ao
    return ratio - 1 - (1 + ratio) * bps / 10000


def score(batch, market):
    validate(batch)
    ref = price_index(market, BENCHMARK_CODE)
    sessions = sorted(d for d in ref if d <= batch["reviewed"])
    if not sessions:
        raise ValueError("1306の日足がありません")
    rows = []
    for e in batch["events"]:
        code = to5(e["code"])
        stock = price_index(market, code)
        window = [d for d in sessions if d > e["release"]][:max(HORIZONS)]
        if sessions[0] > e["release"] or len(window) < max(HORIZONS):
            raise ValueError("公表日前後の営業日が不足しています")
        if any(d not in ref for d in stock if e["release"] < d <= window[-1]):
            raise ValueError("1306の営業日が一致しません")
        selected = qualified(e)
        item = dict(code=e["code"], release=e["release"], entry=window[0],
                    numeric=selected, view=e["view"], kept=selected and e["view"] == "keep")
        for h in HORIZONS:
            days = window[:h]
            ret = outcome(stock, days, BPS)
            item[str(h)] = dict(exit=days[-1], stock=ret, etf=outcome(ref, days, 0),
                                text=ret if item["kept"] else 0.0)
        rows.append(item)
    pool = [r for r in rows if r["numeric"]]
    report = dict(date=batch["reviewed"], stage="retrospective", bps=BPS, model_calls=0,
                  total=len(rows), qualified=len(pool), kept=sum(r["kept"] for r in pool),
                  uncertain=sum(r["view"] == "uncertain" for r in pool), rows=rows, results={})
    if pool:
        for h in HORIZONS:
            pairs = [r[str(h)] for r in pool]
            report["results"][str(h)] = dict(numeric=mean(p["stock"] for p in pairs),
                                             text=mean(p["text"] for p in pairs),
                                             etf=mean(p["etf"] for p in pairs),
                                             delta=mean(p["text"] - p["stock"] for p in pairs))
    return report


def run(out, root):
    inputs = list((out / "inputs").glob("*.json"))
    if len(inputs) != 1:
        raise ValueError("固定した入力を1件用意してください")
    data = read(inputs[0])
    fingerprint = data.pop("fingerprint")
    if (fingerprint != digest(data) or data["date"] != inputs[0].stem
            or data["batch"]["reviewed"] != data["date"]
            or data["algorithm"] != digest(Path(__file__).read_text(encoding="utf-8"))):
        raise ValueError("判定・コードが固定時と違います")
    if any((root / "daily").glob("*.csv")):
        raise ValueError("過去チャートだけのフォルダを使用してください")
    market, rep = load_store(root, value_scale=1000)
    if rep.errors or rep.refetch:
        raise ValueError("日足の再確認が必要です")
    if (root / "splits.csv").exists():
        market = restore(market, root / "splits.csv")
    result = score(data["batch"], market)
    result["fingerprint"] = fingerprint
    save_once(out / "results", result["date"], result, indent=2)
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("lock", "score"))
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--input", type=Path)
    ap.add_argument("--root", type=Path)
    args = ap.parse_args(argv)
    try:
        if args.action == "lock":
            if not args.input:
                ap.error("--input が必要です")
            print(lock(args.out, read(args.input)))
            return
        if not args.root:
            ap.error("--root が必要です")
        report = run(args.out, args.root)
        print(f"事後比較　全{report['total']}件、数値通過{report['qualified']}件、文章通過{report['kept']}件")
        if not report["results"]:
            print("比較保留")
        for h, result in report["results"].items():
            print(f"{h}営業日　数値 {result['numeric']:+.2%}　文章併用 {result['text']:+.2%}　"
                  f"差 {result['delta'] * 100:+.2f}pt　ETF {result['etf']:+.2%}")
    except (KeyError, TypeError, OSError, ValueError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    main()
