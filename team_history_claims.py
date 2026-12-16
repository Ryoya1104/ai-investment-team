"""日足だけの過去試験で、強気の根拠が後日も成立したかを検査する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
from pathlib import Path

from light_windows import root_dir
from swing.forward import digest
import team_exchange as ex
import team_history as history
import team_history_score as scoring
import team_hypotheses
from team_inputs import private_folder
import team_session
import team_synthesis


def company(code, calendar, signals, checks, price, market):
    start, origin, days = calendar
    if len(start) != history.WINDOW or start[-1] != origin or not days:
        raise ValueError("判定日までの日足の期間を確認してください")
    if any(d not in market for d in [*start, *days]):
        raise ValueError("照合済みの営業日に不足があります")
    claim = checks["強気"]
    if claim != ex.SKIP and (claim not in ex.PRIMARY or not claim.startswith(("T", "B"))
                             or signals.get(claim) != 1):
        raise ValueError("初回の価格根拠を確認できません")
    prior = [market[d].get(code) for d in start]
    if any(b is None or b.code != code or b.date != d for b, d in zip(prior, start)):
        raise ValueError("元の候補の100営業日を確認できません")
    if scoring.series_return(market, code, origin, days) != price:
        raise ValueError("価格の集計と見直し条件の期間が一致しません")
    series = prior + [market[d].get(code) for d in days] if price is not None else None
    result = team_hypotheses.trace(series, code, claim, origin, days)
    return dict(result, claim=claim, change_pct=price, single=checks["単独"], lead=checks["統括"])


def trace(source, day, record, scored, market):
    packet = source["packets"][day]
    dates = source["calendar"]
    index = dates.index(day) + 1
    prior = dates[index-history.WINDOW:index]
    end = index + scored["horizon"]
    days = dates[index:end]
    if (packet["date"] != day or packet["start"] != prior[0] or scored["date"] != day
            or len(days) != scored["horizon"] or days[0] != scored["first"] or days[-1] != scored["last"]
            or set(scored["companies"]) != set(packet["rows"])):
        raise ValueError("元資料と集計の対象期間または会社が異なります")
    if record["state"] != "complete":
        if record["state"] not in ("no_candidates", "held"):
            raise ValueError("未確定の試験です")
        return dict(state=record["state"], rows={})
    if set(record["initial"]["rows"]) != set(packet["rows"]):
        raise ValueError("初回の対象が不一致です")
    rows = {}
    study = record["test"]
    for label, row in packet["rows"].items():
        checks = record["initial"]["rows"][label]
        data = company(row["code"], (prior, day, days), row["research"]["signals"], checks,
                       scored["companies"][label], market)
        data["opinions"] = {}
        if label in study.get("topics", {}):
            if checks["強気"] == ex.SKIP or study["topics"][label]["強気"] != checks["強気"]:
                raise ValueError("当初の強気と対話で用いた根拠が異なります")
            for role in team_synthesis.MODELS:
                values = study["rows"][role][label]["仮説"]["values"]
                if len(values) != len(team_synthesis.TESTS) or not set(values) <= set(team_synthesis.STANCES):
                    raise ValueError("統括の対照に不足があります")
                for name, value in zip(team_synthesis.TESTS, values):
                    data["opinions"][f"{role}_{name}"] = value
        rows[label] = data
    return dict(state="complete", rows=rows)


def count(rows):
    rows = list(rows)
    reached = [r for r in rows if r["status"] in ("review", "recovered")]
    maintained = [r for r in rows if r["status"] == "maintained"]
    return dict(total=len(rows), measured=len(maintained) + len(reached),
                reached=len(reached), recovered=sum(r["status"] == "recovered" for r in rows),
                maintained_down=sum(r["change_pct"] < 0 for r in maintained),
                reached_up=sum(r["change_pct"] > 0 for r in reached),
                missing=sum(r["status"] == "missing" for r in rows),
                no_claim=sum(r["status"] == "no_claim" for r in rows))


def summarize(reports):
    items = [row for day in reports.values() for row in day["rows"].values()]
    groups, changed = {}, {}
    for pair, (left, right) in scoring.PAIRS.items():
        if pair == "initial":
            continue
        for key in (left, right):
            groups[key] = {s: count(r for r in items if r["opinions"].get(key) == s)
                           for s in team_synthesis.STANCES}
        changed[pair] = count(r for r in items if r["opinions"]
                              and r["opinions"][left] != r["opinions"][right])
    different = [r for r in items if (r["single"]["評価"] == "追跡") != (r["lead"]["評価"] == "追跡")]
    return dict(days=dict(Counter(d["state"] for d in reports.values())), all=count(items),
                changed_selection=count(different), has_topic=count(r for r in items if r["opinions"]),
                by_stance=groups, changed=changed)


def compare(source, series, reports, market):
    samples = {}
    for variant, records in reports.items():
        scores = series["runs"][variant]
        if digest(records) != scores["trials"] or digest(source) != scores["source"]:
            raise ValueError("異なる対象または試験の採点です")
        samples[variant] = {}
        for n in history.PERIODS:
            snapshots = scores["horizons"][str(n)]["daily"]
            daily = {d: trace(source, d, r, snapshots[d], market) for d, r in records.items()}
            samples[variant][str(n)] = dict(daily=daily, summary=summarize(daily))
    return dict(date=source["date"], version=1, scores=series["checksum"], results=samples)


def evaluate(root, folder, source, *, save=False):
    observed = {}

    def check(market, series, reports):
        observed.update(compare(source, series, reports, market))

    series, records = scoring.evaluate(root, folder, source, observe=check)
    result = dict(observed, checksum=digest(observed))
    team_session.fixed(folder / "claims", source["date"], result, save)
    return result, series, records


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    root, folder = root_dir(), private_folder(args.folder)
    source = history.freeze(root, folder, args.as_of.isoformat())
    result, _, _ = evaluate(root, folder, source, save=args.save)
    for key, comparison in result["results"].items():
        for n, group in comparison.items():
            summary = group["summary"]
            print(key, n, "営業日目", summary["all"])
            if n == str(history.PRIMARY):
                print("追跡した会社の違い", summary["changed_selection"], "対話対象", summary["has_topic"]["total"])
    print("仮説を見直す条件の点検。配当やコストを含む運用、予測の正否は判定しません。")


if __name__ == "__main__":
    main()
