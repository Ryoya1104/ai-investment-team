"""前年同期と比べられる売上と営業損益を独立に復元する。元の議論は変更しない。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime

import light_results as results
from swing.forward import digest
import team_monthly_filings as filings
import team_notes
from team_session import fixed

NAME = "statement-contrast"
PLAN = dict(version=1, source="as_published", fields=["Sales", "OP"], use_percentage=False,
            both_periods=True, changes_priority=False, orders=False)


def compare(field, previous, current):
    if field not in PLAN["fields"] or any(v is not None and type(v) is not int for v in (previous, current)):
        raise ValueError("売上高と営業損益の円単位の資料が必要です")
    title = "売上高" if field == "Sales" else "営業損益"
    if previous is None or current is None:
        when = "両期" if previous is current else "前年同期" if previous is None else "当期"
        return dict(state="missing", fact=when+"の"+title+"の金額が未確認")
    if field == "Sales":
        term = "増加" if current > previous else "減少" if current < previous else "横ばい"
        return dict(state="observed", fact="売上高は前年同期比で"+term)
    if previous < 0:
        if current < 0:
            term = "縮小" if current > previous else "拡大" if current < previous else "同額"
            fact = "営業赤字が"+term
        else:
            fact = "営業赤字から"+("黒字へ転換" if current else "損益ゼロへ")
    elif previous > 0:
        if current > 0:
            term = "増加" if current > previous else "減少" if current < previous else "横ばい"
            fact = "営業黒字で利益は"+term
        else:
            fact = "営業黒字から"+("赤字へ転換" if current else "損益ゼロへ")
    else:
        fact = "前年同期の営業損益ゼロから"+("黒字へ" if current > 0 else "赤字へ") if current else "両期の営業損益はゼロ"
    return dict(state="observed", fact=fact)


def verify_periods(latest, older, cutoff):
    for row in (latest, older):
        results.check_period(row)
        if filings.published(row) > cutoff:
            raise ValueError("公表時刻が確認時点を超えています")
        flags = row["flags"]
        if len(flags) != len(set(flags)) or not set(flags) <= team_notes.QUESTIONS.keys() & results.FLAGS.keys():
            raise ValueError("会計上の注記を確認してください")
    if (latest["DiscNo"] == older["DiscNo"] or latest["DocType"] != older["DocType"]
            or latest["CurPerType"] != older["CurPerType"] or "RetroRst" in latest["flags"]
            or not all(results.same_last_year(latest[k], older[k], end=k.endswith("En")) for k in results.DATES)):
        raise ValueError("同じ会計基準・連結区分の前年同期ではありません")


def inspect(summary, reason, cutoff):
    expected = summary["comparison"] if summary["status"] == "linked" else summary["status"]
    if expected != "matched":
        if reason != expected:
            raise ValueError("比較を保留した理由が異なります")
        return dict(state="held", reason=reason)
    latest, older = summary["current"], summary["previous"]
    verify_periods(latest, older, cutoff)
    measures = {}
    for key in PLAN["fields"]:
        measures[key] = compare(key, older[key], latest[key])
        if results.change(latest[key], older[key]) != summary["changes"][key]:
            raise ValueError("金額と当初の増減が一致しません")
    missing = any(summary["changes"][k]["pct"] is None for k in measures)
    if reason != ("growth_unavailable" if missing else None):
        raise ValueError("当初の比較可否が合いません")
    return dict(state="partial" if missing else "prepared", reason=reason, measures=measures,
                current=list(latest["flags"]), previous=list(older["flags"]),
                dates={k: dict(end=row["CurPerEn"], published=filings.published(row).isoformat())
                       for k, row in (("current", latest), ("previous", older))})


def statements(entry):
    if entry["state"] not in ("partial", "prepared"):
        raise ValueError("前年同期の数値を比較できません")
    data = {key: entry["measures"][key]["fact"] for key in PLAN["fields"]}
    for title, when in (("当期の注記", "current"), ("前年同期の注記", "previous")):
        data[title] = [results.FLAGS[k] for k in entry[when]]
    return data


def company(day, code, evidence):
    summary = evidence["summary"]
    cutoff = datetime.fromisoformat(evidence["cutoff"])
    received = datetime.fromisoformat(evidence["received"])
    if (summary["code"] != code or summary["received"] != evidence["received"] or received.tzinfo is None
            or cutoff.isoformat() != day+"T"+filings.CUTOFF.isoformat()+"+09:00" or received < cutoff
            or evidence["history"] not in ("observed", "empty")):
        raise ValueError("候補日・発表時点・会社が当初の資料と異なります")
    return dict(code=code, evidence=digest(evidence), **inspect(summary, evidence["reason"], cutoff))


def calculate(enriched):
    if (enriched.get("checksum") != digest({k: v for k, v in enriched.items() if k != "checksum"})
            or enriched["stage"] != "publication_time_only"):
        raise ValueError("復元した決算資料が必要です")
    daily, totals, profit = {}, Counter(), Counter()
    for day, packet in enriched["packets"].items():
        rows = daily[day] = {}
        if (packet["date"] != day or day > enriched["date"] or set(packet["rows"]) != set(packet["evidence"])
                or len({r["code"] for r in packet["rows"].values()}) != len(packet["rows"])):
            raise ValueError("候補日や会社の記録を確認してください")
        for label, original in packet["rows"].items():
            row = rows[label] = company(day, original["code"], packet["evidence"][label])
            if (row["state"] == "prepared") == ("fundamental" in original["research"]["missing"]):
                raise ValueError("以前の資料不足の扱いと異なります")
            totals[row["state"]] += 1
            if row["state"] != "partial":
                continue
            profit[row["measures"]["OP"]["fact"]] += 1
            totals["with_flags"] += bool(row["previous"] or row["current"])
            for k in PLAN["fields"]:
                totals[k] += row["measures"][k]["state"] == "observed"
    report = dict(date=enriched["date"], plan=PLAN, source=digest(enriched), daily=daily,
                  totals=dict(totals), profit=dict(profit))
    return dict(report, checksum=digest(report))


def restore(folder, enriched, *, save=False):
    value = calculate(enriched)
    fixed(folder/"publications"/NAME, value["date"], value, save)
    return value


def evaluate(args, *, save=False):
    folder, archive = filings.locations(args)
    source, _, _ = filings.trials.load(folder, args.from_month, args.as_of, args.prior)
    enriched = filings.restore(folder/"publications", source, archive, args.snapshot.isoformat())
    return restore(folder, enriched, save=save)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    filings.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    data = evaluate(args, save=args.save)
    print("当初の資料と金額での確認", data["totals"])
    print("率を使えない場合の営業損益", data["profit"])
    print("公表時点での金額差の確認。注記の影響は未判定、判断の変更・モデルの呼び出し・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
