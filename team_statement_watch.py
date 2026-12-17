"""月初の独立確認と業績補足で残った確認事項を、後の日足と公表で点検する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import math

from earnings_study import read
import light_news
import light_results as results
from swing.bars import readjust
from swing.forward import digest, JST
from swing.indicators import sma
import team_exchange as ex
import team_history as history
import team_hypotheses as hypotheses
import team_independent_dialogue as independent
import team_monthly_filings as filings
import team_monthly_followup as actual
import team_monthly_priority as priority
import team_partial_finance as finance
import team_risk_notes as notes
from team_session import fixed
from team_signals import direction
import team_statement_dialogue as dialogue

NAME = "statement-watch"
PLAN = dict(version=1, periods=list(history.PERIODS), price_reference="fixed_at_origin", next_filing="first_visible",
            source="publication_time", repeat_assessment=False, orders=False, changes_priority=False)


def levels(series, code, day, sessions, original):
    if not original:
        return {}
    dates = [b.date for b in series]
    start = len(series)-len(sessions)-1
    if (not set(original) <= {"R1", "R2"} or not sessions or start < 25 or dates != sorted(set(dates))
            or dates[start:] != [day, *sessions] or any(b.code != code for b in series)
            or any(not math.isfinite(v) or v <= 0 for b in series for v in (b.c, b.l, b.factor))):
        raise ValueError("逆張りの点検に必要な会社と日足の期間が不正です")
    known = readjust(series[:start+1])
    avg = sma(known, start-1, 25)
    bar = known[-1]
    initial = dict(R1=-1 if bar.ac <= avg else int(bar.al <= avg),
                   R2=direction(f"{(bar.ac/known[-6].ac-1)*100:.2f}"))
    if any(initial[k] != v for k, v in original.items()):
        raise ValueError("逆張りの元の観測を再現できません")
    output = {k: [] for k in original}
    for i in range(start+1, len(series)):
        bars = readjust(series[:i+1])
        thresholds = dict(R1=sma(bars, start-1, 25), R2=bars[start-5].ac)
        for k in original:
            close, ref = bars[-1].ac, thresholds[k]
            output[k].append(0 if math.isclose(close, ref, rel_tol=1e-12) else (1 if close > ref else -1))
    return {k: dict(values=values, first_above=next((d for d, s in zip(sessions, values) if s == 1), None),
                    first_not_above=next((d for d, s in zip(sessions, values) if s != 1), None))
            for k, values in output.items()}


def next_result(updates, archive, previous):
    # 同じ期末の訂正も取り上げ、次の累計期間とは区別する。
    if not previous:
        return dict(status="no_origin")
    reports = [v for v in updates if light_news.category(v) == "statement"]
    if not reports:
        return dict(status="unpublished")
    try:
        for row in reports:
            results.check_period(row)
    except (KeyError, TypeError, ValueError):
        return dict(status="invalid")
    end = previous["CurPerEn"]
    revised = any(v["CurPerEn"] == end for v in reports)
    future = [v for v in reports if v["CurPerEn"] > end]
    if not future:
        return dict(status="same_period" if revised else "older_period")
    moment = min(filings.published(r) for r in future)
    group = [r for r in future if filings.published(r) == moment]
    stamp = dict(published=moment.isoformat(), corrected_before=any(
        v["CurPerEn"] == end and filings.published(v) <= moment for v in reports))
    if len(group) != 1:
        return dict(status="ambiguous", **stamp)
    latest = group[0]
    visible = [r for r in archive if filings.published(r) <= moment]
    summary = results.summarize(visible)
    if not summary.get("current") or summary["current"]["DiscNo"] != latest["DiscNo"]:
        return dict(status="invalid", **stamp)
    reason = summary["comparison"] if summary["status"] == "linked" else summary["status"]
    if reason == "matched":
        missing = any(summary["changes"][key]["pct"] is None for key in ("Sales", "OP"))
        reason = "growth_unavailable" if missing else None
    item = finance.inspect(summary, reason, moment)
    now = results.STATEMENT.fullmatch(latest["DocType"])
    prior = results.STATEMENT.fullmatch(previous["DocType"])
    changed = now.groups()[1:] != prior.groups()[1:]
    return dict(status=item["state"], details=item, document=results.document(latest),
                changed_basis=changed, **stamp)


def releases(day, last, code, record, evidence, claim):
    cutoff, end = actual.closed(day), actual.closed(last)
    if (day >= last or record["code"] != code or datetime.fromisoformat(record["received"]) < end
            or record["status"] not in ("observed", "empty")):
        raise ValueError("決算の照合時点と会社を確認してください")
    signals, _, check = filings.observations(day, code, record)
    if digest(check) != digest(evidence):
        raise ValueError("候補当時の決算の版が異なります")
    rows = record["rows"]
    later = [r for r in rows if cutoff < filings.published(r) <= end]
    first = min((filings.published(v) for v in later), default=None)
    origin = evidence["summary"].get("current")
    next_one = (next_result(later, rows, origin) if record["status"] == "observed"
                else dict(status="empty"))
    seen = sorted(light_news.category(v) for v in later if filings.published(v) == first)
    output = dict(first=first.isoformat() if first else None, categories=seen,
                  amount=len(later), next=next_one, history=record["status"])
    if claim.startswith("F"):
        if signals.get(claim) != 1 or claim not in ex.CHECKS:
            raise ValueError("決算の元の根拠が異なります")
        result = actual.first_release(claim, evidence, later, rows)
        if result["status"] == "observed":
            trigger = result["sign"] < 0 if claim == "F4" else result["sign"] <= 0
            result["test"] = "review" if trigger else "maintained"
        output["claim"] = result
    return output


def select(bundle, base, additional):
    samples = bundle[1]
    background, comparison = base[1], additional[1]
    if not samples.keys() == background.keys() == comparison.keys():
        raise ValueError("再点検対象の日付が合いません")
    targets = {}
    for day, (plan, data) in samples.items():
        cases = targets[day] = {}
        for before, rows in (background[day], comparison[day]):
            if before["plan"] != digest(plan) or before["subjects"] != digest(rows):
                raise ValueError("元の判断と補足の対象が異なります")
        independent_items = background[day][1]
        partial = comparison[day][1]
        labels = {v["company"] for v in independent_items.values()} | set(partial)
        for lab in sorted(labels):
            case = data["cases"][lab]
            key = data["prior"][lab]["強気"]
            subjects = [v for v in independent_items.values() if v["company"] == lab]
            if (key not in ex.CHECKS or case["signs"].get(key) != 1 or case["gate"] != "passed"
                    or any(v["claim"] != key for v in subjects)
                    or lab in partial and partial[lab]["before"]["強気"] != key):
                raise ValueError("確認する主張が一致しません")
            items = sorted(v["topic"] for v in subjects)
            cases[lab] = dict(key=key, independent=items, statement=lab in partial,
                              anchors={k: case["signs"][k] for k in items if k in ("R1", "R2")})
    return targets


def follow(day, n, calendar, market, code, case, evidence, record):
    start = calendar.index(day)+1
    window = calendar[start-history.WINDOW:start]
    if n not in history.PERIODS or len(window) != history.WINDOW or not window or window[-1] != day:
        raise ValueError("必要な過去の日足を確認してください")
    sessions = calendar[start:start+n]
    if len(sessions) < n:
        return dict(status="not_due", available=len(sessions))
    originals = [market[d].get(code) for d in window]
    if None in originals:
        raise ValueError("判断時点の会社を再現できません")
    series = originals+[market[d].get(code) for d in sessions]
    key = case["key"]
    later = releases(day, sessions[-1], code, record, evidence, key)
    if any(bar is not None and (bar.code != code or bar.date != d)
           for d, bar in zip(window+sessions, series, strict=True)):
        raise ValueError("日足の銘柄や日付が正しくありません")
    if None in series:
        prices = dict(status="missing")
    else:
        prices = dict(status="observed", anchors=levels(series, code, day, sessions, case["anchors"]))
    claim = hypotheses.trace(None if None in series else series, code, key, day, sessions)
    if claim["status"] == "needs_filing":
        claim = later.pop("claim")
    return dict(status="due", last=sessions[-1], claim=claim, prices=prices, releases=later)


def audit(targets, enriched, market, records):
    calendar = enriched["calendar"]
    if (calendar != sorted(set(calendar)) or not calendar or calendar[-1] != enriched["date"]
            or set(targets) != enriched["packets"].keys() or not set(calendar) <= market.keys()):
        raise ValueError("営業日や資料に不足があります")
    daily = {}
    for day, entries in targets.items():
        companies = daily[day] = {}
        packet = enriched["packets"][day]
        for label, case in entries.items():
            code = packet["rows"][label]["code"]
            if packet["date"] != day or code not in records:
                raise ValueError("基準日または会社に不足があります")
            horizons = {str(n): follow(day, n, calendar, market, code, case, packet["evidence"][label], records[code])
                        for n in history.PERIODS}
            companies[label] = dict(code=code, case=case, horizons=horizons)
    data = dict(plan=PLAN, date=enriched["date"], targets=digest(targets), source=digest(enriched), daily=daily)
    return dict(data, checksum=digest(data))


def from_priority(args, bundle, decisions, reviews, evidence, *, save=False):
    trials = independent.from_priority(bundle, decisions, reviews)
    added = dialogue.from_priority(bundle, decisions, evidence)
    targets = select(bundle, trials, added)
    folder, archive = filings.locations(args)
    source, market = bundle[-2:]
    if bundle[0].parents[2] != folder:
        raise ValueError("元の判断と保存先が一致しません")
    enriched = read(folder/"publications"/"inputs"/(source["date"]+".json"))
    spec = filings.plan(source, args.snapshot.isoformat())
    records, sha = filings.obtain(folder/"publications", archive, spec, lambda: datetime.now(JST))
    if (sha != enriched["archive"] or evidence["source"] != digest(enriched)
            or enriched["history"] != digest(source) or digest(filings.enrich(source, records, sha)) != digest(enriched)):
        raise ValueError("記録済みの業績資料と開示が異なります")
    data = audit(targets, enriched, market, records)
    fixed(folder/"publications"/NAME, data["date"], data, save)
    return data


def evaluate(args, *, save=False):
    bundle = priority.prepare(args)
    decisions, fresh = priority.conduct(bundle)
    if fresh:
        raise ValueError("当初の判断が必要です")
    reviews = notes.monthly(bundle, decisions)
    evidence = dialogue.source(bundle, args.snapshot.isoformat())
    return from_priority(args, bundle, decisions, reviews, evidence, save=save)


def summary(data):
    all_items = [row for entries in data["daily"].values() for row in entries.values()]
    out = {}
    for n in history.PERIODS:
        key = str(n)
        items = [r["horizons"][key] for r in all_items]
        due = [r for r in items if r["status"] == "due"]
        out[key] = dict(total=len(items), due=len(due), first=sum(bool(v["releases"]["first"]) for v in due),
                        next=dict(Counter(v["releases"]["next"]["status"] for v in due)),
                        original=dict(Counter(v["claim"].get("test", v["claim"]["status"]) for v in due)))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    filings.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    data = evaluate(args, save=args.save)
    print("営業日別の確認", summary(data))
    print("候補時点の後の開示と日足。モデルへの依頼・元の判断への反映・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
