"""会社・決算期ごとの網羅性を照合し、親会社帰属利益による絞り込みを業種別に調べる。"""
from __future__ import annotations

import argparse
from calendar import monthrange
from pathlib import Path
import re
from statistics import mean

import earnings_audit as audit
import earnings_control as control
import earnings_study as study
from dividend_replay import source_url
from forecast_revision import original
from swing.backtest import BENCHMARK_CODE
from swing.forward import digest, fingerprints
from swing.record_store import save_once
from swing.rss import to5
from weekly_review import history

EXCLUSIONS = {"adjusted_only", "period_change", "incomparable"}


def coverage(scope, batch):
    study.validate(batch)
    if not isinstance(scope, dict) or scope.get("reviewed") != batch["reviewed"]:
        raise ValueError("決算の確認日が一致しません")
    through = study.parse_day(scope["through"])
    if through > study.parse_day(scope["reviewed"]) or not source_url(scope.get("selection_source")):
        raise ValueError("価格の最終日または母集団の出典を確認してください")
    study.required(scope, "selection")
    periods, issuers = scope["periods"], scope["issuers"]
    if (not isinstance(periods, list) or not periods or periods != sorted(set(periods))
            or not isinstance(issuers, dict) or not issuers or not isinstance(scope["exclusions"], list)):
        raise ValueError("対象の期末、会社、除外一覧が不正です")
    for period in periods:
        d = study.parse_day(period)
        if d.day != monthrange(d.year, d.month)[1] or d > through:
            raise ValueError("対象期末は価格最終日までの月末にしてください")
    for code, item in issuers.items():
        if (not isinstance(code, str) or not re.fullmatch("[0-9][0-9A-Z]{3}", code)
                or to5(code) == BENCHMARK_CODE or not isinstance(item, dict)
                or type(item.get("year_end_month")) is not int or not 1 <= item["year_end_month"] <= 12
                or study.required(item, "group") != item["group"]):
            raise ValueError("会社のコード・分類・決算月を確認してください")
    missing = {(code, d) for code in issuers for d in periods}
    for excluded, events in ((False, batch["events"]), (True, scope["exclusions"])):
        for row in events:
            if not isinstance(row, dict):
                raise ValueError("開示または除外の記録が不正です")
            code, end = row["code"], row["period_end"]
            key = code, end
            if key not in missing:
                raise ValueError("母集団との不一致または比較と除外の重複があります")
            missing.remove(key)
            if not study.parse_day(end) <= study.parse_day(row["release"]) <= through:
                raise ValueError("対象期末から価格最終日までの公表日が必要です")
            if excluded:
                if row["category"] not in EXCLUSIONS or not source_url(row.get("source")):
                    raise ValueError("除外区分または出典が不正です")
                for field in ("section", "reason"):
                    study.required(row, field)
            elif row["months"] != ((study.parse_day(end).month - issuers[code]["year_end_month"]) % 12 or 12):
                raise ValueError("決算月と累計月数が一致しません")
    if missing:
        raise ValueError("対象会社の開示か根拠付きの除外が不足しています")
    return {c: v["group"] for c, v in issuers.items()}


def protocol(locked, scope, income):
    coverage(scope, locked["batch"])
    control.incomes(locked, income)
    files = [Path(m.__file__) for m in (study, control, audit)] + [Path(__file__)]
    versions = {p.name: digest(p.read_text(encoding="utf-8")) for p in files}
    if locked["algorithm"] != versions["earnings_study.py"]:
        raise ValueError("決算の判定コードが変わっています")
    return dict(date=locked["date"], scope=scope, income=income, versions=versions,
                fingerprint=locked["fingerprint"], primary=20, bps=study.BPS)


def lock(out, scope, income):
    plan = protocol(original(out), scope, income)
    return save_once(out / "population", plan["date"], dict(plan, checksum=digest(plan)), indent=2)


def summarize(rows, data, days):
    pool = [r for r in rows if r["numeric"]]
    withheld = [dict(code=r["code"], release=r["release"]) for r in pool if not r["kept"]]
    result = dict(total=len(rows), qualified=len(pool), positive=len(pool) - len(withheld),
                  withheld=withheld, returns={}, accounts={})
    if not pool:
        return result
    for h in map(str, study.HORIZONS):
        # 再利用する集計の text 欄は、この試験では親会社帰属利益の条件を通過した枠の騰落率。
        filtered = [dict(r, **{h: dict(r[h], text=r[h]["stock"] if r["kept"] else 0.0)}) for r in pool]
        stability = audit.stability(filtered, h)
        result["returns"][h] = dict(numeric=mean(r[h]["stock"] for r in filtered),
                                    positive=mean(r[h]["text"] for r in filtered),
                                    etf=mean(r[h]["etf"] for r in filtered), **stability)
    for order in ("low_first", "high_first"):
        base = audit.account_check(data, rows, days, False, order, detail=True)
        positive = audit.account_check(data, rows, days, True, order, detail=True)
        both = base["filled"] and positive["filled"]
        result["accounts"][order] = dict(
            numeric=base, positive=positive,
            same_fills=base["executions"] == positive["executions"] if both else None,
            delta_yen=positive["net_yen"] - base["net_yen"] if both else None)
    return result


def compare(locked, scope, income, market):
    groups = coverage(scope, locked["batch"])
    values = control.incomes(locked, income)
    through = scope["through"]
    if any(not bars or bars[-1].date != through for bars in market.values()):
        raise ValueError("価格履歴の末尾が固定した価格最終日と異なります")
    stamp = digest(fingerprints(market, through))
    report = study.score(locked["batch"], market)
    data, days = audit.market_window(report, market)
    rows = [dict(r, kept=r["numeric"] and values[r["code"], r["release"]] > 0) for r in report["rows"]]
    by_group = {}
    for label in sorted(set(groups.values())):
        selected = [r for r in rows if groups[r["code"]] == label]
        group = summarize(selected, data, days)
        group["excluded"] = sum(groups[e["code"]] == label for e in scope["exclusions"])
        by_group[label] = group
    return dict(date=report["date"], through=through, data=stamp, stage="retrospective", model_calls=0,
                bps=study.BPS, expected=len(groups)*len(scope["periods"]), excluded=len(scope["exclusions"]),
                combined=summarize(rows, data, days), by_group=by_group)


def run(out, root):
    locked = original(out)
    doc = study.read(out / "population" / (locked["date"] + ".json"))
    checksum = doc.pop("checksum")
    plan = protocol(locked, doc["scope"], doc["income"])
    if digest(doc) != checksum or digest(plan) != checksum:
        raise ValueError("母集団・入力資料・比較コードのいずれかが変わりました")
    result = dict(compare(locked, doc["scope"], doc["income"], history(root)), population=checksum)
    save_once(out / "coverage", result["date"], result, indent=2)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("action", choices=("lock", "score"))
    for key in ("scope", "income", "root"):
        parser.add_argument("--" + key, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "lock":
            if not args.scope or not args.income or args.root:
                parser.error("固定には --scope と --income を指定してください")
            print(lock(args.out, study.read(args.scope), study.read(args.income)))
            return
        if not args.root or args.scope or args.income:
            parser.error("採点には --root を指定してください")
        result = run(args.out, args.root)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        parser.error(str(exc))
    print("事後検証", result["expected"], "対象、比較除外", result["excluded"])
    for label, item in [("全体", result["combined"]), *result["by_group"].items()]:
        detail = item["returns"].get("20")
        value = "保留" if detail is None else f'{detail["delta"]*100:+.2f}ポイント'
        print(label, "数値通過", item["qualified"], "最終黒字", item["positive"], "20日差", value)


if __name__ == "__main__":
    main()
