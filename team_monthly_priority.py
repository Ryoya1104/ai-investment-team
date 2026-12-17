"""月初の仮条件だけを復元し、議論を固定してリスクと優先を点検する。"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_deliberation as debate
import team_deliberation_cross as cross
import team_exchange as ex
import team_focus_trial as trial
import team_monthly_dates as dates
import team_monthly_filing_trial as filing

NAME = "calendar-priority"
ARMS = cross.ARMS
GUIDE = dict(version=1, fixed="specialists_through_dialogue", risk="one_after_gate",
             single=True, first_lead=True, arms=list(ARMS), timing=debate.TIMING,
             skip_forced=True, orders=False, changes_priority=False)
LIMIT = 3+len(ARMS)


def without_risk(team):
    return {label: {k: v for k, v in row.items() if k != "リスク"} for label, row in team.items()}


def check_original(group, old, extra):
    cases = group["cases"]
    team = group["team"]
    initial = old["initial"]
    labels = set(cases)
    if (initial["single"] != ex.SKIP or initial["lead"] != ex.SKIP or extra["state"] != "complete"
            or extra["turns"]["original"] != group["initial"] or extra["topics"] != group["topics"]
            or extra["rounds"] != group["rounds"] or set(initial["rows"]) != labels or labels != team.keys()
            or any(case["gate"] != "unknown_schedule" for case in cases.values())):
        raise ValueError("同じ日・資料に対する元の見方と議論を確認できません")
    debate.validate(group["topics"], group["rounds"])

    def checked(job):
        name = job["name"]
        items = [v for v in old["logs"]+old.get("reused", []) if v["name"] == name]
        role = "peer" if name == "risk" else "original"
        if len(items) != 1 or items[0]["actor"] != role or items[0]["request"] != digest(job):
            raise ValueError("元の依頼に差があります")
        if name == "risk":
            return json.dumps({label: row["リスク"] for label, row in team.items()})
        return json.dumps(dict({label: row["単独"] for label, row in initial["rows"].items()}, 優先=ex.SKIP))
    single = ex.appraisal(cases, checked)
    risks = ex.risk_review(cases, without_risk(team), checked)
    if (single["priority"] != ex.SKIP or set(single["rows"]) != labels
            or risks != {label: row["リスク"] for label, row in team.items()}):
        raise ValueError("単独またはリスク担当の元の回答が一致しません")
    if group["topics"]:
        for arm in ARMS:
            cross.verify_question(group, extra, arm)


def subject(group, new, packet):
    if set(group["cases"]) != set(new) or set(packet["rows"]) != set(new):
        raise ValueError("仮条件を確認する対象が異なります")
    cases = {}
    for label, case in group["cases"].items():
        original, revised = packet["rows"][label], new[label]
        if any(original[k] != revised[k] for k in ("code", "name")):
            raise ValueError("仮条件と当初の会社が異なります")
        status = revised["screen"]["status"]
        if (status not in ex.SCREENS or status == "passed" and revised["calendar"]["status"] != "known"
                or case["gate"] != "unknown_schedule"):
            raise ValueError("仮条件を確認できません")
        cases[label] = dict(case, gate=status)
    if not any(c["gate"] == "passed" for c in cases.values()):
        return {}
    return dict(cases=cases, prior=without_risk(group["team"]), topics=group["topics"], rounds=group["rounds"])


def prepare(args, *, observe=None):
    bundle = dates.inputs(args)
    folder, _, inputs, enriched, spec = bundle
    reference = filing.Reference(folder, inputs, args.prior, enriched)
    first = {}
    packets, settings, _ = debate.archive(reference, observe=first.update)
    anchor = spec["date"]
    extra, n = debate.conduct(folder/"publications"/"reconsider"/anchor, packets, settings)
    market = dates.prices.histories(folder, inputs[0], lookback=True)
    verified = dates.restore(bundle, market=market)
    if n or set(extra) != set(packets) or set(packets) != set(verified["daily"]):
        raise ValueError("すべての月の元の結果を確認してください")
    samples = {}
    for day, (old, base) in packets.items():
        if not base:
            if verified["daily"][day] or extra[day]["state"] != "not_applicable":
                raise ValueError("確認できていない月初があります")
            data = {}
        else:
            check_original(base, first[day], extra[day])
            data = subject(base, verified["daily"][day], enriched["packets"][day])
        plan = dict(date=day, source=old["source"], original=digest(first[day]), dialogue=digest(extra[day]),
                    calendar=digest(verified), subjects=digest(data), initial=old["initial"],
                    models=list(debate.MODELS), instructions=digest(GUIDE), orders=False, changes_priority=False)
        samples[day] = plan, data
    if observe:
        observe(first, extra)
    root = folder/dates.NAME/"priority"/anchor
    return root, samples, settings, verified, inputs[0], market


def eligible(cases, team=None):
    choices = []

    def inspect(job):
        choices.extend(job["schema"]["properties"]["優先"]["enum"])
        return "{}"
    ex.appraisal(cases, inspect, team)
    if not choices or choices[-1] != ex.SKIP:
        raise ValueError("選択可能な会社を確認できません")
    return choices[:-1]


def examine(data, call):
    cases, prior = data["cases"], data["prior"]
    turns = {}
    available = dict(single=eligible(cases))
    if available["single"]:
        single = ex.appraisal(cases, lambda job: call("original", job))
        if single["priority"] is None or set(single["rows"]) != set(cases):
            return dict(state="held", stopped_at="single")
        turns["single"] = single
    risks = ex.risk_review(cases, prior, lambda job: call("peer", job))
    if set(risks) != set(cases):
        return dict(state="held", stopped_at="risk")
    team = {lab: dict(before, リスク=risks[lab]) for lab, before in prior.items()}
    available["lead"] = eligible(cases, team)
    if available["lead"]:
        arms = ("lead", *ARMS) if data["topics"] else ("lead",)
        for arm in arms:
            proof = team if arm == "lead" else debate.materials(team, data["topics"], data["rounds"], arm)

            def ask(job):
                if job["schema"]["properties"]["優先"]["enum"] != [*available["lead"], ex.SKIP]:
                    raise ValueError("統括で選べる候補が条件間で変わりました")
                return call("original", dict(job, name=arm))
            answer = ex.appraisal(cases, ask, proof, reverse=arm.endswith("_reverse"),
                                  guidance="" if arm == "lead" else debate.TIMING)
            if answer["priority"] is None or set(answer["rows"]) != set(cases):
                return dict(state="held", stopped_at=arm)
            turns[arm] = answer
    return dict(state="complete", available=available, risks=risks, turns=turns)


def required(samples):
    return sum((LIMIT if data["topics"] else 3) for _, data in samples.values() if data)


def conduct(bundle, limit=0, runner=None, progress=None):
    root, samples, settings, *_ = bundle
    if limit > required(samples):
        raise ValueError("対象日の上限を超えています")
    return trial.run(root, samples, settings, limit, runner, None, progress, name=NAME, instructions=GUIDE,
                     per_day=LIMIT, experiment=examine)


def status(report, arm):
    """機械的な除外、リスクと主張の確認後に対象なし、確認不要、任意の留保を区別。"""
    if arm not in ("single", "lead", *ARMS):
        raise ValueError("対象外の条件です")
    if report["state"] == "not_applicable":
        return "screened"
    if report["state"] != "complete":
        raise ValueError("議論の保留を見送りとみなせません")
    options = report["available"]["single" if arm == "single" else "lead"]
    if not options:
        return "no_options"
    if arm not in report["turns"]:
        if arm in ARMS:
            return "no_topics"
        raise ValueError("必要な比較がありません")
    pick = report["turns"][arm]["priority"]
    if pick == ex.SKIP:
        return "declined"
    if pick not in options or report["turns"][arm]["rows"][pick]["評価"] != "追跡":
        raise ValueError("優先が選べる条件と一致しません")
    return "selected"


def summarize(samples, results):
    if set(samples) != set(results):
        raise ValueError("確認した日付に不足があります")
    choices = {arm: Counter() for arm in ("single", "lead", *ARMS)}
    for day, (plan, data) in samples.items():
        record = results[day]
        if not data and record["state"] != "not_applicable":
            raise ValueError("仮条件に該当しない日です")
        if data:
            if (record["state"] != "complete" or record["date"] != day or record["protocol"] != digest(plan)
                    or set(record["risks"]) != set(data["cases"])):
                raise ValueError("受信した判定を確認できません")
            team = {lab: dict(row, リスク=record["risks"][lab]) for lab, row in data["prior"].items()}
            avail = dict(single=eligible(data["cases"]), lead=eligible(data["cases"], team))
            expected = {"single"} if avail["single"] else set()
            if avail["lead"]:
                expected.add("lead")
                if data["topics"]:
                    expected.update(ARMS)
            if (record["available"] != avail or set(record["turns"]) != expected
                    or len(record["logs"]) != 1+len(expected)):
                raise ValueError("条件別の質問または回答が不足しています")
        for arm, counts in choices.items():
            counts[status(record, arm)] += 1
    return {k: dict(c) for k, c in choices.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    dates.filings.add_options(parser)
    parser.add_argument("--limit", required=True, type=int)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--inspect", action="store_true")
    args = parser.parse_args(argv)
    if args.limit < 0 or args.limit and (args.inspect or not args.codex):
        parser.error("確認は上限0。新規の試行では公式CLIを指定してください")
    bundle = prepare(args)
    _, samples, settings, checks, *_ = bundle
    print("日程・予算の仮条件", checks["counts"]["screens"], "全期間の上限", required(samples), flush=True)
    if args.inspect:
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元のCLIの設定と一致しません")
        for model in debate.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def progress(day, report, n):
        print(day, report["state"], report.get("stopped_at", ""), "新規", n, flush=True)
    results, n = conduct(bundle, args.limit, runner, progress)
    print("今回の新規", n)
    if set(results) != set(samples) or any(r["state"] == "held" for r in results.values()):
        return 1
    for k, values in summarize(samples, results).items():
        print(k, values)
    print("議論を固定して後日再検査。元の判断・優先を維持。発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
