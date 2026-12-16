"""月初の対話で挙がった根拠・懸念を、後日の日足で同じ条件により点検する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from pathlib import Path

from earnings_study import read
from swing.forward import digest
from swing.record_store import save_once
import team_history as history
import team_hypotheses as bull
from team_inputs import private_folder
import team_issue_path as bear
import team_monthly_comparison as comparison
import team_monthly_filing_trial as financial
import team_monthly_quality as quality
import team_monthly_score as scores
import team_monthly_trial as monthly


def trace(day, window, sessions, packet, record, issues, market):
    if record["state"] != "complete":
        if issues or record["state"] not in ("held", "no_candidates"):
            raise ValueError("議論と完了状態が一致しません")
        return {}
    labels = packet["rows"]
    answers = record["initial"]["rows"]
    if set(labels) != set(answers) or not issues.keys() <= labels.keys():
        raise ValueError("根拠と会社の対応を確認できません")
    if (len(window) != history.WINDOW or window[-1] != day or not sessions or
            window + sessions != sorted(set(window + sessions))):
        raise ValueError("根拠を再計算する期間が異なります")
    output = {}
    for label, company in labels.items():
        code = company["code"]
        bars = [market[d].get(code) for d in window + sessions]
        if (None in bars[:len(window)] or
                any(b is not None and (b.date != d or b.code != code)
                    for d, b in zip(window + sessions, bars, strict=True))):
            raise ValueError("登録時の会社または日足が異なります")
        series = None if None in bars else bars
        key = answers[label]["強気"]
        claim = bull.trace(series, code, key, day, sessions)
        concerns = issues.get(label, {}).get("issues", {})
        states = bear.trace(series, code, day, sessions, concerns)
        output[label] = dict(code=code, key=key, claim=claim, concerns=states)
    return output


def summarize(days, daily, quality_rows):
    companies = [company for d in days for company in daily[d].values()]
    issues = [(quality_rows[d][label]["issues"][k], result)
              for d in days for label, row in daily[d].items() for k, result in row["concerns"].items()]
    def count(entries):
        observed = [v for v in entries if v["status"] == "observed"]
        return dict(total=len(entries), states=dict(Counter(v["status"] for v in entries)),
                    ever_above=sum(v["first"] is not None for v in observed),
                    last_above=sum(v["values"][-1] == 1 for v in observed),
                    last_flat=sum(v["values"][-1] == 0 for v in observed),
                    last_below=sum(v["values"][-1] == -1 for v in observed),
                    last_unknown=sum(v["values"][-1] is None for v in observed),
                    missing_days=sum(v["missing"] for v in observed))
    return dict(days=len(days), companies=len(companies),
                claims=dict(Counter(r["claim"]["status"] for r in companies)),
                all=count([v for _, v in issues]),
                unselected=count([v for a, v in issues if a["entry"] == "未選択"]),
                faded=count([v for a, v in issues if a["before"] and not a["after"]]),
                remaining=count([v for a, v in issues if a["after"]]))


def audit(source, records, report, prices, market):
    calendar = source["calendar"]
    packets = source["packets"]
    if (calendar != sorted(set(calendar)) or report["source"] != digest(source)
            or report["trials"] != digest(records) or set(packets) != set(records)
            or set(packets) != set(report["daily"]) or not set(source["overlap"]) <= packets.keys()):
        raise ValueError("対話と元の候補が異なります")
    horizons = {}
    quality_rows = report["daily"]
    for horizon in history.PERIODS:
        period = prices["horizons"][str(horizon)]
        daily, not_due = {}, {}
        for d, packet in packets.items():
            start = calendar.index(d) + 1
            window = calendar[start-history.WINDOW:start]
            sessions = calendar[start:start+horizon]
            if len(sessions) < horizon:
                not_due[d] = len(sessions)
                continue
            row = period["daily"].get(d)
            if (not row or (row["date"], row["first"], row["last"]) != (d, sessions[0], sessions[-1])
                    or set(row["companies"]) != set(packet["rows"])):
                raise ValueError("元の価格比較と検証対象が一致しません")
            daily[d] = trace(d, window, sessions, packet, records[d], quality_rows[d], market)
        if not_due != period["not_due"] or set(daily) != set(period["daily"]):
            raise ValueError("営業日の到来状況が価格比較と異なります")
        groups = dict(full=sorted(daily), new_dates=sorted(set(daily)-set(source["overlap"])))
        summaries = {k: summarize(days, daily, quality_rows) for k, days in groups.items()}
        horizons[str(horizon)] = dict(daily=daily, not_due=not_due, summary=summaries)
    result = dict(date=source["date"], version=1, quality=digest(report), scores=digest(prices),
                  overlap=source["overlap"], horizons=horizons)
    return dict(result, checksum=digest(result))


def check(folder, name, data, *, save=False):
    path = folder / name / (data["date"]+".json")
    if save:
        save_once(path.parent, data["date"], data, indent=2)
    if not path.exists() or digest(read(path)) != digest(data):
        raise ValueError(name+" が未保存か再計算が一致しません")


def evaluate(folder, inputs, ref=None, *, save=False):
    source = inputs[0]
    records = monthly.verified_results(folder, inputs)
    market = scores.histories(folder, source, lookback=True)
    original = scores.confirm(folder, scores.summarize(source, records, market))
    if ref is None:
        report = quality.audit(source, records)
        check(folder, "quality", report)
        result = audit(source, records, report, original, market)
        check(folder, "claims", result, save=save)
    else:
        after = ref.verified()
        paired = comparison.summarize(source, ref.enriched, original, records, after)
        check(folder / "publications", "comparisons", paired)
        report = paired["quality"]
        result = audit(ref.enriched, after, report, paired, market)
        check(folder / "publications", "claims", result, save=save)
    return result, report


def display(result):
    for h, period in result["horizons"].items():
        for key, summary in period["summary"].items():
            print(h, key, "月数", summary["days"], "会社", summary["companies"], summary["claims"])
            for group in ("all", "unselected", "faded", "remaining"):
                row = summary[group]
                print(group, row["states"], "一度でも上回る", row["ever_above"],
                      "最終日に上回る", row["last_above"], "最終日比較不能", row["last_unknown"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    monthly.add_options(parser)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--snapshot", type=date.fromisoformat)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    if bool(args.archive) != bool(args.snapshot):
        parser.error("決算追加は保存先と取得日を併記してください")
    folder = private_folder(args.folder)
    if args.archive:
        ref, inputs = financial.load(args)
    else:
        ref = None
        inputs = monthly.load(folder, args.from_month, args.as_of, args.prior)
    result, _ = evaluate(folder, inputs, ref, save=args.save)
    display(result)
    print("後日の日足で観測を照合しました。正誤や損益は評価していません。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
