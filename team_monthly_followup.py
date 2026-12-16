"""月初に使った決算の根拠を、次の対象開示で初めて確認できたかを点検する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime

import light_finance as finance
import light_results as statements
from swing.forward import JST, digest
import team_monthly_claims as claims
import team_monthly_filing_trial as trial
import team_monthly_filings as filings
from team_signals import direction


def closed(day):
    return datetime.combine(date.fromisoformat(day), filings.CUTOFF, JST)


def forecast(row, current, previous):
    if finance.fiscal(row) != (previous["start"], previous["end"]):
        return dict(status="different_year")
    nxt = finance.forecast_source(row, finance.basis(current))
    if row["DocType"] != "EarnForecastRevision" and statements.actual(row)["flags"]:
        return dict(status="notes")
    if nxt["status"] != "reported":
        return dict(status=nxt["status"])
    value = nxt["op"] - previous["op"]
    return dict(status="observed", sign=direction(str(value)), end=previous["end"])


def next_actual(visible, row, current, key):
    statements.check_period(row)
    if row["CurPerEn"] == current["CurPerEn"]:
        return dict(status="same_period")
    if finance.basis(row) != finance.basis(current):
        return dict(status="basis_changed")
    actual = statements.actual(row)
    if actual["flags"]:
        return dict(status="notes")
    if key == "F3":
        cf = statements.yen(row.get("CFO"))
        if cf is None:
            return dict(status="missing")
        return dict(status="observed", sign=direction(str(cf)), end=row["CurPerEn"])
    summary = statements.summarize(visible)
    if summary["status"] != "linked" or summary["current"]["DiscNo"] != row["DiscNo"]:
        return dict(status="inconsistent")
    if summary["comparison"] != "matched":
        return dict(status=summary["comparison"])
    if summary["previous"]["flags"]:
        return dict(status="notes")
    field = {"F1": "Sales", "F2": "OP"}[key]
    growth = summary["changes"][field]["pct"]
    if growth is None:
        return dict(status="growth_unavailable")
    return dict(status="observed", sign=direction(growth), end=row["CurPerEn"])


def first_release(key, support, later, rows):
    if key == "F5":
        return dict(status="read_notes")
    current = support["summary"]["current"]
    targets = []
    for row in later:
        if "FinancialStatements" in row["DocType"]:
            end = row.get("CurPerEn")
            try:
                older = date.fromisoformat(end).isoformat() == end and end < current["CurPerEn"]
            except (TypeError, ValueError):
                older = False
            if not older:
                targets.append(row)
        elif key == "F4" and row["DocType"] == "EarnForecastRevision":
            targets.append(row)
    if not targets:
        return dict(status="unpublished")
    when = min(filings.published(r) for r in targets)
    group = [r for r in targets if filings.published(r) == when]
    if len(group) != 1:
        return dict(status="ambiguous", published=when.isoformat())
    row = group[0]
    visible = [r for r in rows if filings.published(r) <= when]
    try:
        if key == "F4":
            result = forecast(row, current, support["facts"]["outlook"])
        else:
            result = next_actual(visible, row, current, key)
    except (ValueError, TypeError, KeyError, OverflowError):
        result = dict(status="invalid")
    return dict(result, published=when.isoformat(), document=statements.document(row))


def review(d, last, packet, label, item, record):
    raw = packet["rows"][label]
    if (item["code"] != raw["code"] or d != packet["date"] or d >= last or
            datetime.fromisoformat(record["received"]) < closed(last)):
        raise ValueError("期限または会社が一致しません")
    signs, _, evidence = filings.observations(d, raw["code"], record)
    original = {k: v for k, v in raw["research"]["signals"].items() if k.startswith("F")}
    if (digest(evidence) != digest(packet["evidence"][label]) or
            original != {k: v for k, v in signs.items() if k.startswith("F")}):
        raise ValueError("当初の決算を再現できません")
    requests = {}
    if item["claim"]["status"] == "needs_filing":
        requests[item["key"]] = "claim"
    for key, row in item["concerns"].items():
        if row["status"] == "needs_filing":
            if key in requests:
                raise ValueError("強気の根拠と懸念が重複しています")
            requests[key] = "concern"
    later = [r for r in record["rows"] if closed(d) < filings.published(r) <= closed(last)]
    result = {}
    for key, role in requests.items():
        sign = 1 if role == "claim" else (0 if key == "F5" else -1)
        if key not in ("F1", "F2", "F3", "F4", "F5") or signs.get(key) != sign:
            raise ValueError("初回の論点と比較方向が異なります")
        entry = first_release(key, evidence, later, record["rows"])
        if entry["status"] == "observed":
            if role == "claim":
                triggered = entry["sign"] < 0 if key == "F4" else entry["sign"] <= 0
                entry["test"] = "review" if triggered else "maintained"
            else:
                entry["test"] = "above" if entry["sign"] > 0 else "not_above"
        result[key] = dict(role=role, **entry)
    return result


def audit(enriched, source, records):
    calendar = enriched["calendar"]
    periods = {}
    for h, period in source["horizons"].items():
        daily = {}
        for d, entries in period["daily"].items():
            last = calendar[calendar.index(d)+int(h)]
            packet = enriched["packets"][d]
            daily[d] = {label: review(d, last, packet, label, item, records[item["code"]])
                        for label, item in entries.items()}
        counts = {}
        for k in ("full", "new_dates"):
            items = [v for d, companies in daily.items() if k == "full" or d not in enriched["overlap"]
                     for row in companies.values() for v in row.values()]
            counts[k] = {role: dict(Counter(v.get("test", v["status"]) for v in items if v["role"] == role))
                         for role in ("claim", "concern")}
        periods[h] = dict(daily=daily, not_due=period["not_due"], counts=counts)
    result = dict(date=enriched["date"], version=1, source=digest(source), input=digest(enriched),
                  horizons=periods, overlap=enriched["overlap"])
    return dict(result, checksum=digest(result))


def evaluate(ref, inputs, archive, snapshot, source, *, save=False):
    folder = ref.folder / "publications"
    spec = filings.plan(inputs[0], snapshot)
    records, sha = filings.obtain(folder, archive, spec, lambda: datetime.now(JST))
    if sha != ref.enriched["archive"]:
        raise ValueError("当初の資料と決算履歴の版が異なります")
    result = audit(ref.enriched, source, records)
    claims.check(folder, "followup", result, save=save)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    filings.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    folder, archive = filings.locations(args)
    ref, inputs = trial.load(args)
    source, _ = claims.evaluate(folder, inputs, ref)
    result = evaluate(ref, inputs, archive, args.snapshot.isoformat(), source, save=args.save)
    for h, data in result["horizons"].items():
        for group, summaries in data["counts"].items():
            print(h, group, "強気", summaries["claim"], "懸念", summaries["concern"])
    print("月初後の開示を照合しました。追加の依頼・元の判断への反映なし。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
