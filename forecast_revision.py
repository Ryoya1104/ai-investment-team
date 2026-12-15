"""当日の通期連結営業利益予想と直前の同じ指標を照合する。研究用・オフライン。"""
from __future__ import annotations

import argparse
from calendar import monthrange
from collections import Counter
from datetime import date
from pathlib import Path
from statistics import mean
from urllib.parse import urlsplit

import earnings_audit as audit
import earnings_study as study
from swing.forward import digest
from swing.record_store import save_once

OTHER = {"adjusted_profit", "ebitda", "qualitative", "unverified"}
ARMS = ("growth", "upward", "both")


def fiscal_end(event):
    end = study.parse_day(event["period_end"])
    if end.day != monthrange(end.year, end.month)[1]:
        raise ValueError("月末締めの決算が必要です")
    months = event["months"]
    offset = 12 if months == 12 else 12 - months
    years, month = divmod(end.month - 1 + offset, 12)
    year = end.year + years
    return date(year, month + 1, monthrange(year, month + 1)[1]).isoformat()


def evidence(item):
    if not isinstance(item, dict):
        raise ValueError("予想の出典が必要です")
    study.required(item, "section")
    link = urlsplit(study.required(item, "source"))
    if link.scheme != "https" or not link.hostname or link.username is not None:
        raise ValueError("資料のHTTPS URLが必要です")
    return study.parse_day(item["release"])


def classify(locked, extra):
    if (not isinstance(extra, dict) or extra.get("fingerprint") != locked["fingerprint"]
            or not isinstance(extra.get("events"), list)):
        raise ValueError("固定した決算に対応する予想一覧が必要です")
    expected = {(e["code"], e["release"]): e for e in locked["batch"]["events"]}
    seen = {}
    for row in extra["events"]:
        release = evidence(row)
        key = row["code"], row["release"]
        if key in seen or key not in expected or row["source"] != expected[key]["source"]:
            raise ValueError("予想資料の不一致または重複")
        end = row["fiscal_end"]
        if end != fiscal_end(expected[key]) or release >= study.parse_day(end):
            raise ValueError("予想の対象期が違います")
        metric, value, prior = row["metric"], row["million"], row["previous"]
        if metric in OTHER:
            if value is not None or prior is not None:
                raise ValueError("比較不能の資料に連結営業利益額を指定できません")
            seen[key] = "unavailable"
            continue
        if metric != "operating_profit" or type(value) is not int:
            raise ValueError("連結営業利益は百万円単位の整数で指定してください")
        if (evidence(prior) >= release or prior["code"] != row["code"]
                or prior["fiscal_end"] != end or prior["metric"] != metric
                or prior["source"] == row["source"] or type(prior["million"]) is not int):
            raise ValueError("前回の公表日・対象・指標または金額を確認してください")
        delta = value - prior["million"]
        seen[key] = "up" if delta > 0 else "down" if delta < 0 else "flat"
    if seen.keys() != expected.keys():
        raise ValueError("予想資料が不足しています")
    latest = {}
    for row in sorted(extra["events"], key=lambda r: r["release"]):
        key = row["code"], row["fiscal_end"]
        if row["metric"] != "operating_profit":
            continue
        previous, known = row["previous"], latest.get(key)
        if known and (previous["release"] < known["release"] or
                      (previous["release"] == known["release"] and
                       (previous["source"], previous["million"]) != (known["source"], known["million"]))):
            raise ValueError("既に照合した直前の予想と一致しません")
        latest[key] = row
    return seen


def compare(report, market, changes):
    keys = {(r["code"], r["release"]) for r in report["rows"]}
    if keys != changes.keys() or set(changes.values()) - {"up", "flat", "down", "unavailable"}:
        raise ValueError("判定と決算の組み合わせを確認してください")
    pool = []
    for r in report["rows"]:
        change = changes[r["code"], r["release"]]
        if change == "unavailable":
            continue
        up = change == "up"
        pool.append(dict(r, growth=r["numeric"], upward=up, both=up and r["numeric"]))
    summary = dict(date=report["date"], stage="retrospective", model_calls=0, bps=study.BPS,
                   total=len(keys), comparable=len(pool), counts=dict(Counter(changes.values())),
                   reviewed_report=digest(report), selected={}, returns={}, accounts={})
    if not pool:
        return summary
    data, days = audit.market_window(report, market)
    for arm in ARMS:
        rows = [dict(r, numeric=r[arm]) for r in pool]
        summary["selected"][arm] = sum(r[arm] for r in pool)
        for h in map(str, study.HORIZONS):
            result = summary["returns"].setdefault(h, {})
            result[arm] = mean(r[h]["stock"] if r[arm] else 0.0 for r in pool)
        for order in ("low_first", "high_first"):
            accounts = summary["accounts"].setdefault(order, {})
            accounts[arm] = audit.account_check(data, rows, days, False, order, detail=True)
    for h, result in summary["returns"].items():
        result["etf"] = mean(r[h]["etf"] for r in pool)
        result["up_minus_growth"] = result["upward"] - result["growth"]
    for accounts in summary["accounts"].values():
        up, growth = accounts["upward"]["net_yen"], accounts["growth"]["net_yen"]
        accounts["up_minus_growth_yen"] = up - growth if None not in (up, growth) else None
    return summary


def original(out):
    files = list((out / "inputs").glob("*.json"))
    if len(files) != 1:
        raise ValueError("固定した決算入力が1件必要です")
    locked = study.read(files[0])
    study.validate(locked["batch"])
    if (locked["fingerprint"] != digest({k: v for k, v in locked.items() if k != "fingerprint"})
            or locked["date"] != files[0].stem or locked["date"] != locked["batch"]["reviewed"]):
        raise ValueError("元の決算入力が変わっています")
    return locked


def lock(out, extra):
    locked = original(out)
    changes = classify(locked, extra)
    rows = [dict(code=c, release=d, change=change) for (c, d), change in sorted(changes.items())]
    record = dict(date=locked["date"], forecasts=extra, rows=rows,
                  algorithm=digest(Path(__file__).read_text(encoding="utf-8")))
    return save_once(out / "forecasts", record["date"], dict(record, checksum=digest(record)), indent=2)


def run(out, root):
    locked = original(out)
    saved = study.read(out / "forecasts" / (locked["date"] + ".json"))
    checksum = saved.pop("checksum")
    if (saved["date"] != locked["date"] or digest(saved) != checksum
            or saved["algorithm"] != digest(Path(__file__).read_text(encoding="utf-8"))):
        raise ValueError("固定した予想またはコードが変わりました")
    changes = classify(locked, saved["forecasts"])
    report, market = audit.replay(out, root)
    if report["fingerprint"] != locked["fingerprint"]:
        raise ValueError("元の判定が変わりました")
    result = dict(compare(report, market, changes), forecasts=checksum)
    save_once(out / "revisions", result["date"], result, indent=2)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("lock", "score"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--input", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "lock":
            if not args.input or args.root:
                parser.error("固定には --input を指定してください")
            print(lock(args.out, study.read(args.input)))
            return
        if not args.root or args.input:
            parser.error("採点には --root を指定してください")
        result = run(args.out, args.root)
    except (KeyError, TypeError, ValueError, OSError, OverflowError) as exc:
        parser.error(str(exc))
    print(f"事後検証　比較可能 {result['comparable']}/{result['total']}件、"
          f"上方修正 {result['counts'].get('up', 0)}件")
    if not result["comparable"]:
        print("比較保留")
    for h, item in result["returns"].items():
        print(f"{h}営業日　実績 {item['growth']:+.2%}　上方修正 {item['upward']:+.2%}　両方 {item['both']:+.2%}")
    for order, rows in result["accounts"].items():
        gap = rows["up_minus_growth_yen"]
        print(order, "上方修正と実績条件の差", "保留" if gap is None else f"{gap:+,.2f}円")


if __name__ == "__main__":
    main()
