"""月初の価格変化を未調整の元データと回答から別計算する。保存済みの結果は変更しない。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from decimal import Decimal as D
import hashlib
import json
from math import prod
from pathlib import Path

from earnings_study import read
from swing.forward import digest
import team_history as history
from team_inputs import private_folder
import team_monthly_comparison as comparison
import team_monthly_filing_trial as filing_trial
import team_monthly_score as scores
import team_monthly_trial as trials

ETF = "13060"
GROUPS = {"initial": ("single", "lead"), "A": ("original_facts", "original_debate"),
          "B": ("peer_facts", "peer_debate"), "A_reverse": ("original_facts_reversed", "original_debate_reversed"),
          "B_reverse": ("peer_facts_reversed", "peer_debate_reversed")}


def expect(valid):
    if not valid:
        raise ValueError("月初の回答・対象群・価格または平均が別計算と一致しません")


def agree(recorded, expected):
    if recorded is None or expected is None:
        expect(recorded is expected)
    else:
        expect(type(recorded) in (float, int) and abs(D(str(recorded))-expected) < D("0.00000001"))


def raw_prices(folder, source):
    audit = read(folder / "audit" / (source["date"]+".json"))
    expect(audit.pop("checksum") == digest(audit) == source["audit_sha"])
    expect(list(audit["days"]) == source["calendar"])
    wanted = {v["code"] for p in source["packets"].values() for v in p["rows"].values()} | {ETF}
    found = {}
    for d in source["calendar"]:
        if d < min(source["packets"]):
            continue
        roster, bars = [f.read_bytes() for f in history.files(folder / "cache", d)]
        expect([hashlib.sha256(raw).hexdigest() for raw in (roster, bars)] == audit["days"][d])
        listed = {r["Code"] for r in json.loads(roster)["rows"] if r["Date"] == d}
        members = wanted & listed
        found[d] = {r["Code"]: r for r in json.loads(bars, parse_float=D)["rows"]
                    if r["Date"] == d and r["Code"] in members}
    return found


def percent(prices, sessions, code):
    values = [prices[d].get(code) for d in sessions]
    if any(not v or v["C"] is None for v in values):
        return None
    initial = D(values[0]["O"])
    final = D(values[-1]["C"])
    factors = prod((D(r["AdjFactor"]) for r in values[1:]), start=D(1))
    expect(initial > 0 and final > 0 and factors > 0)
    return (final/(initial*factors)-1)*100


def selections(record, labels):
    batches = {"all": list(labels)}
    if record["state"] == "complete":
        rows = record["initial"]["rows"]
        expect(set(rows) == set(labels))
        for name, role in (("single", "単独"), ("lead", "統括")):
            batches[name] = [k for k in labels if rows[k][role]["評価"] == "追跡"]
        if record["test"]["state"] == "complete":
            for actor, cases in record["test"]["rows"].items():
                for i, kind in enumerate(("facts", "facts_reversed", "debate", "debate_reversed")):
                    batches[actor+"_"+kind] = [k for k, choice in cases.items()
                                                if choice["仮説"]["values"][i] == "支持を維持"]
    return batches


def check_day(row, d, sessions, values, benchmark, selections, tally):
    expect(row["date"] == d and row["first"] == sessions[0] and row["last"] == sessions[-1])
    expect(set(row["companies"]) == set(values))
    for k, ref in values.items():
        agree(row["companies"][k], ref)
        tally["companies" if ref is not None else "missing"] += 1
    agree(row["benchmark_pct"], benchmark)
    tally["etf"] += 1
    answers = {}
    for key, group in row["groups"].items():
        labels = selections.get(key, [])
        expect(sorted(group["members"]) == sorted(labels))
        absent = [k for k in labels if values[k] is None]
        expect(sorted(group["absent"]) == sorted(absent))
        valid = bool(labels) and not absent
        expected = sum(values[k] for k in labels)/len(labels) if valid else None
        expect((group["status"] == "measured") == valid)
        agree(group.get("pct"), expected)
        answers[key] = expected
        tally["groups"] += 1
    answers["etf"] = benchmark
    return answers


def averages(result, target, values, keys):
    usable = {d: values[d] for d in target if d in values and all(values[d][k] is not None for k in keys)}
    expect(result["days"] == len(usable) and sorted(result.get("dates", result.get("paired", {}))) == sorted(usable))
    expect(sorted(result["skipped"]) == sorted((set(target) & set(values))-set(usable)))
    if not usable:
        expect("means" not in result)
        return
    means = {k: sum(r[k] for r in usable.values())/len(usable) for k in [*keys, "etf"]}
    if len(keys) == 3:
        a, b, _ = keys
        ref = dict(before=means[a], after=means[b], delta=means[b]-means[a],
                   all_pct=means["all"], etf=means["etf"])
    else:
        a, b, c, d, _ = keys
        ref = dict(means, chart_gap=means[b]-means[a], filing_gap=means[d]-means[c],
                   single_shift=means[c]-means[a], lead_shift=means[d]-means[b],
                   gap_shift=means[d]-means[c]-means[b]+means[a])
    expect(ref.keys() == result["means"].keys())
    for key, item in ref.items():
        agree(result["means"][key], item)


def verify(source, reports, market, data, *, extra=None):
    calendar = source["calendar"]
    dates = sorted(source["packets"])
    tally = Counter()
    for period in (1, 5, 20):
        current = data["horizons"][str(period)]
        due, rates = {}, {}
        for d, packet in source["packets"].items():
            start = calendar.index(d)+1
            sessions = calendar[start:start+period]
            if len(sessions) < period:
                due[d] = len(sessions)
                continue
            rows = packet["rows"]
            values = {k: percent(market, sessions, item["code"]) for k, item in rows.items()}
            benchmark = percent(market, sessions, ETF)
            batch = selections(reports[d], rows)
            if extra is not None:
                new = selections(extra[d], rows)
                batch = dict(all=list(rows), chart_single=batch.get("single", []), chart_lead=batch.get("lead", []),
                             filing_single=new.get("single", []), filing_lead=new.get("lead", []))
            rates[d] = check_day(current["daily"][d], d, sessions, values, benchmark, batch, tally)
        expect(set(current["daily"]) == set(rates) and current["not_due"] == due)
        tally["not_due"] += len(due)
        for scope in ("full", "new_dates"):
            target = [d for d in dates if scope == "full" or d not in source["overlap"]]
            result = current["comparisons"][scope]
            if extra is None:
                for name, pair in GROUPS.items():
                    averages(result[name], target, rates, (*pair, "all"))
                    tally["comparisons"] += 1
            else:
                expect(result["pending"] == [d for d in target if d in due])
                averages(result, target, rates, ("chart_single", "chart_lead", "filing_single", "filing_lead", "all"))
                tally["comparisons"] += 1
    return dict(tally)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trials.add_options(parser)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--snapshot", type=date.fromisoformat)
    args = parser.parse_args(argv)
    if bool(args.archive) != bool(args.snapshot):
        parser.error("決算を検査する場合は取得版と場所を指定してください")
    folder = private_folder(args.folder)
    if args.archive:
        ref, inputs = filing_trial.load(args)
        data, extra = comparison.evaluate(ref, inputs)
        records = ref.reports
    else:
        inputs = trials.load(folder, args.from_month, args.as_of, args.prior)
        data, records = scores.evaluate(folder, inputs)
        extra = None
    source = inputs[0]
    prices = raw_prices(folder, source)
    result = verify(source, records, prices, data, extra=extra)
    print("決算4群" if extra is not None else "日足のみ", "元資料と照合", result)
    print("モデル依頼と記録の更新なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
