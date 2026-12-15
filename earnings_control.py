"""親会社帰属利益だけを加えた場合と文章併用との差を事後検査する。"""
from __future__ import annotations

import argparse
from pathlib import Path
from statistics import mean

import earnings_audit as review
import earnings_study as study
from swing.forward import digest
from swing.record_store import save_once


def incomes(locked, extra):
    if (not isinstance(extra, dict) or extra.get("fingerprint") != locked["fingerprint"]
            or not isinstance(extra.get("events"), list)):
        raise ValueError("元の試験と対応する損益一覧が必要です")
    expected = {(x["code"], x["release"]): x["source"] for x in locked["batch"]["events"]}
    values = {}
    for item in extra["events"]:
        if not isinstance(item, dict):
            raise ValueError("追加資料の形式が不正です")
        key = item["code"], item["release"]
        if key not in expected or item.get("source") != expected[key] or key in values:
            raise ValueError("決算資料の不一致または重複")
        if type(item.get("parent_million")) is not int:
            raise ValueError("親会社帰属利益は百万円単位の整数で指定してください")
        values[key] = item["parent_million"]
    if values.keys() != expected.keys():
        raise ValueError("親会社帰属利益の欠落")
    return values


def compare(report, market, values):
    data, days = review.market_window(report, market)
    rows = report["rows"]
    filtered = [dict(r, kept=r["numeric"] and values[r["code"], r["release"]] > 0)
                for r in rows]
    pool = [r for r in filtered if r["numeric"]]
    result = dict(date=report["date"], stage="retrospective", reviewed_report=digest(report),
                  qualified=len(pool), positive=sum(r["kept"] for r in pool), returns={}, accounts={})
    if not pool:
        return result
    for h in map(str, study.HORIZONS):
        control = mean(r[h]["stock"] if r["kept"] else 0.0 for r in pool)
        text = mean(r[h]["text"] for r in pool)
        result["returns"][h] = dict(positive=control, text=text, text_minus_positive=text - control)
    for order in ("low_first", "high_first"):
        base = review.account_check(data, filtered, days, True, order, detail=True)
        text = review.account_check(data, rows, days, True, order, detail=True)
        both = base["filled"] and text["filled"]
        result["accounts"][order] = dict(
            positive=base, text=text,
            same_fills=(base["executions"] == text["executions"]) if both else None,
            text_minus_positive_yen=text["net_yen"] - base["net_yen"] if both else None)
    return result


def run(out, root, path):
    report, market = review.replay(out, root)
    locked = study.read(out / "inputs" / (report["date"] + ".json"))
    if locked["fingerprint"] != report["fingerprint"]:
        raise ValueError("元の入力が変わりました")
    extra = study.read(path)
    result = compare(report, market, incomes(locked, extra))
    result["input"] = extra
    save_once(out / "control", result["date"], result, indent=2)
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    for arg in ("--out", "--root", "--income"):
        ap.add_argument(arg, type=Path, required=True)
    args = ap.parse_args(argv)
    try:
        result = run(args.out, args.root, args.income)
    except (KeyError, ValueError, OSError, TypeError) as exc:
        ap.error(str(exc))
    print("事後比較　数値通過", result["qualified"], "うち最終黒字", result["positive"])
    if not result["qualified"]:
        print("比較保留")
    for h, row in result["returns"].items():
        print(f"{h}営業日　最終黒字 {row['positive']:+.2%}　文章併用 {row['text']:+.2%}　"
              f"文章併用との差（文章−黒字） {100 * row['text_minus_positive']:+.2f}pt")
    for order, row in result["accounts"].items():
        delta = row["text_minus_positive_yen"]
        label = "保留" if delta is None else f"{delta:+,.2f}円"
        print(order, "文章−黒字", label, "約定内容一致", row["same_fills"])


if __name__ == "__main__":
    main()
