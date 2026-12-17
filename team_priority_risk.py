"""元の議論を伏せてもリスク担当の判定と点検材料が変わらないかを確認する。"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_exchange as ex
import team_focus_trial as archive
import team_monthly_priority as priority
import team_risk_probe as visibility

NAME = "priority-risk"
BLIND = ("blind", "blind_again", "blind_reversed")
SHOWN = ("shown", "shown_again", "shown_reversed")
FRESH = ("blind", "shown_again", "blind_again", "blind_reversed", "shown_reversed")
GUIDE = dict(version=1, comparison=[list(BLIND), list(SHOWN)], added=list(FRESH), actor="peer",
             unchanged_risk=True, orders=False, changes_priority=False)


def request(data, key, call):
    if key not in (*BLIND, *SHOWN):
        raise ValueError("指定のないリスク確認です")
    return visibility.request(data["cases"], (data["prior"], None), "risk", key, call)


def original(data, result):
    cases, prior = data["cases"], data["prior"]
    if (set(cases) != set(prior) or set(cases) != set(result["risks"])
            or any("リスク" in row for row in prior.values())
            or not any(item["gate"] == "passed" for item in cases.values())):
        raise ValueError("候補と前の議論の対応が必要です")

    def check(job):
        previous = [r for r in result["logs"] if r["name"] == "risk"]
        if (len(previous) != 1 or previous[0]["actor"] != "peer"
                or previous[0]["status"] != "completed" or digest(job) != previous[0]["request"]):
            raise ValueError("当初のリスク担当の資料と異なります")
        return json.dumps(result["risks"])

    saved = request(data, "shown", check)
    if saved is None or saved != result["risks"]:
        raise ValueError("当初のリスク確認を復元できません")
    return dict(cases=cases, prior=prior, shown=saved, available=result["available"]["lead"])


def prepare(args):
    bundle = priority.prepare(args)
    results, fresh = priority.conduct(bundle)
    if fresh:
        raise ValueError("元資料の確認が必要です")
    return from_priority(bundle, results)


def from_priority(bundle, results):
    root, samples, settings, *_ = bundle
    priority.summarize(samples, results)
    subjects = {}
    for day, (plan, data) in samples.items():
        prior = results[day]
        row = original(data, prior) if data else {}
        stamp = dict(date=day, initial=prior["state"], priority=digest(prior), plan=digest(plan),
                     models=list(priority.debate.MODELS), subjects=digest(row),
                     instructions=digest(GUIDE), orders=False, changes_priority=False)
        subjects[day] = stamp, row
    return root, subjects, settings, bundle, results


def compare(before, after):
    if len(before) != 3 or len(after) != 3:
        raise ValueError("通常、同文反復と逆順の記録が必要です")
    shift = [a != b for a, b in zip(before, after)]
    steady = len(set(before)) == len(set(after)) == 1
    return dict(blind=before, shown=after, first=shift[0], repeat=shift[1], reverse=shift[2],
                varied_blind=len(set(before)) > 1, varied_shown=len(set(after)) > 1,
                consistent_change=steady and shift[0], consistent_same=steady and not shift[0])


def evaluate(data, answers):
    cases, prior = data["cases"], data["prior"]
    if (set(answers) != set(BLIND+SHOWN) or answers["shown"] != data["shown"]
            or any(set(v) != set(cases) for v in answers.values())):
        raise ValueError("同じ会社のリスク判定が不足しています")
    available = {}
    for name, ratings in answers.items():
        team = {k: dict(before, リスク=ratings[k]) for k, before in prior.items()}
        available[name] = priority.eligible(cases, team)
    if available["shown"] != data["available"]:
        raise ValueError("当初の選択肢が一致しません")
    rows = {}
    eligible = priority.eligible(cases)
    for key, case in cases.items():
        if case["gate"] != "passed":
            continue
        focus = (prior[key].get("弱気") or {}).get(ex.FOCUS, ex.SKIP)
        reply = (prior[key].get("再応答") or {}).get("応答")
        row = rows[key] = dict(focus=focus, reply=reply, eligible=key in eligible)
        for field in ("確認", "注目", "選択可"):
            def extract(name):
                if field == "選択可":
                    return key in available[name]
                return answers[name][key][field]
            row[field] = compare(*[[extract(name) for name in variants] for variants in (BLIND, SHOWN)])
        attention = row["注目"]
        row["to_focus"] = (focus != ex.SKIP and attention["consistent_change"]
                           and attention["shown"][0] == focus)
    return dict(rows=rows, available=available, state="complete")


def examine(data, call):
    answers = dict(shown=data["shown"])
    for name in FRESH:
        def ask(job):
            return call(GUIDE["actor"], dict(job, name="risk_"+name))
        result = request(data, name, ask)
        if result is None:
            return dict(state="held", stopped_at=name)
        answers[name] = result
    return evaluate(data, answers)


def required(samples):
    return sum(bool(row) for _, row in samples.values())*len(FRESH)


def conduct(bundle, limit=0, runner=None, progress=None):
    root, samples, settings, *_ = bundle
    if limit > required(samples):
        raise ValueError("全対象の上限を超えています")
    return archive.run(root, samples, settings, limit, runner, None, progress, name=NAME,
                       instructions=GUIDE, per_day=len(FRESH), experiment=examine)


def summarize(samples, results):
    if set(samples) != set(results):
        raise ValueError("全対象日が必要です")
    rows = []
    counts = Counter()
    for d, (plan, data) in samples.items():
        result = results[d]
        if not data:
            if result["state"] != "not_applicable":
                raise ValueError("仮条件を通る会社がありません")
            continue
        if (result["state"] != "complete" or result["date"] != d or result["protocol"] != digest(plan)
                or [item["name"] for item in result["logs"]] != ["risk_"+k for k in FRESH]
                or any(lg["actor"] != GUIDE["actor"] or lg["status"] != "completed" for lg in result["logs"])
                or set(result["rows"]) != {k for k, v in data["cases"].items() if v["gate"] == "passed"}):
            raise ValueError("確認の途中または件数に不一致があります")
        rows.extend(result["rows"].values())
        counts["days"] += 1
        for variant, available in result["available"].items():
            counts[variant] += bool(available)
    counts.update(companies=len(rows), has_focus=sum(r["focus"] != ex.SKIP for r in rows),
                  to_focus=sum(r["to_focus"] for r in rows))
    fields = {}
    for field in ("確認", "注目", "選択可"):
        counts_by_field = Counter()
        for r in rows:
            change = r[field]
            if change != compare(change["blind"], change["shown"]):
                raise ValueError("反復と逆順の比較が合いません")
            for key, value in change.items():
                if key not in ("blind", "shown"):
                    counts_by_field[key] += value
        fields[field] = dict(counts_by_field)
    return dict(days_and_targets=dict(counts), fields=fields)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    priority.dates.filings.add_options(parser)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--inspect", action="store_true")
    args = parser.parse_args(argv)
    if args.limit < 0 or args.limit and (args.inspect or not args.codex):
        parser.error("照合時は上限0。新規実行には公式CLIを指定してください")
    bundle = prepare(args)
    _, samples, settings, *_ = bundle
    print("リスク追加検査の全期間上限", required(samples), flush=True)
    if args.inspect:
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元のCLI設定と一致しません")
        chatgpt_research.arguments(exe, "schema", priority.debate.MODELS[1])

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def progress(day, result, n):
        print(day, result["state"], result.get("stopped_at", ""), "新規", n, flush=True)
    results, n = conduct(bundle, args.limit, runner, progress)
    print("今回の新規", n)
    if set(results) != set(samples) or any(r["state"] == "held" for r in results.values()):
        return 1
    print(summarize(samples, results))
    print("発言を伏せた場合と、読んだ場合の差。選択肢のみの再確認。優先の変更・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
