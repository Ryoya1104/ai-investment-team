"""業績の改善と限界、日足と業績の違いを一対の事実で説明する追加試験。"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

import chatgpt_research
from earnings_study import read
from swing.forward import digest
import team_exchange as ex
import team_focus_trial as archive
import team_monthly_priority as priority
import team_priority_risk as repeat
import team_statement_dialogue as trial

NAME = "statement-pairs"
STAGES = ("explain", "extra", "original_repeat", "extra_repeat", "original_reverse", "extra_reverse")
ALREADY = ("original", "original_repeat", "original_reverse")
ADDED = ("extra", "extra_repeat", "extra_reverse")
HOLD = "判断保留"
UNRESOLVED = "元の応答を資料から説明できない"
GUIDE = dict(version=1, previous=trial.GUIDE, stages=list(STAGES), reused="statement_added_after",
             target="support_with_loss_or_missing_or_conflict_with_declines", orders=False, changes_priority=False)


def consider(current, previous, opinion, answer):
    lost = current["OP"] is not None and current["OP"] < 0
    partial = any(period[k] is None for k in ("OP", "Sales") for period in (previous, current))
    both_worse = not partial and all(current[k] < previous[k] for k in ("OP", "Sales"))
    if opinion["業績面"] == "補強材料あり" and (lost or partial):
        if not lost:
            return "補強と金額不足"
        continuous = previous["OP"] is not None and previous["OP"] < 0
        return "補強と赤字継続" if continuous else "補強と当期赤字"
    if answer["応答"] == "相反する材料を残す" and both_worse:
        return "両指標が低下"
    return ""


def pair_options(item, current, previous):
    extra = item["extra"]
    good, limits = [], []
    for key in ("Sales", "OP"):
        before, after = previous[key], current[key]
        fact = trial.finance.compare(key, before, after)
        if fact["fact"] != extra[key]:
            raise ValueError("会計期間の金額と元の補足内容が異なります")
        if fact["state"] == "missing" or after < before:
            limits.append(extra[key])
        elif after > before:
            good.append(extra[key])
    if current["OP"] is not None and current["OP"] < 0:
        limits.append("当期も営業赤字" if previous["OP"] is not None and previous["OP"] < 0 else "当期は営業赤字")
    for period in ("当期の注記", "前年同期の注記"):
        if extra[period]:
            limits.append(period+"による影響は未確認")
    claim = item["before"]["強気"]
    support = item["before"]["比較"][claim]
    groups = {p+" ／ "+q: "業績の改善と限界" for p in good for q in limits}
    for value in limits:
        groups[support+" ／ "+value] = "元の主張と業績の限界"
    groups[UNRESOLVED] = "説明困難"
    groups[HOLD] = "保留"
    return groups


def select(rows, saved, financial):
    tests = saved["rounds"]["added"]
    if set(rows) != tests["first"].keys() or trial.analyze(rows, saved["rounds"]) != saved["rows"]:
        raise ValueError("再検討する元の議論の記録を確認してください")
    old = trial.request(rows, "added", "after", tests)
    if [lg["request"] for lg in saved["logs"] if lg["name"] == old["name"]] != [digest(old)]:
        raise ValueError("当初の再検討の依頼が異なります")
    triggers, choices = {}, {}
    for label, item in rows.items():
        summary = financial[label]["summary"]
        now, before = summary["current"], summary["previous"]
        note = trial.finance.company(financial[label]["cutoff"][:10], summary["code"], financial[label])
        if (note["state"] != "partial" or trial.finance.statements(note) != item["extra"]
                or item["before"]["強気"] not in ex.PRIMARY):
            raise ValueError("以前の資料と注記が異なります")
        trigger = consider(now, before, tests["first"][label], tests["reply"][label])
        if trigger:
            triggers[label] = trigger
        choices[label] = pair_options(item, now, before)
    if not triggers:
        return {}
    return dict(rows=rows, tests=tests, choices=choices, targets=triggers)


def ask(data, name, explanation=None):
    tests = data["tests"]
    if name == "explain":
        rows = {k: dict(**v["before"], 業績の補足=v["extra"]) for k, v in data["rows"].items()}
        source = dict(会社=rows, 反証側=tests["first"], 応答=tests["reply"])
        options = {k: dict(照合する材料=list(pairs)) for k, pairs in data["choices"].items()}
        guide = ("強気側として、元の応答に追加で一つ説明を選ぶ。以前の判断を推測する必要はない。"
                 "両側の事実を照合し、売上・営業損益の改善と残る限界の組か、元の主張と業績の懸念の組かを"
                 "区別する。両方悪化した指標から業績内の改善を作らない。"
                 "営業赤字縮小と黒字化、金額不明とゼロ、注記と増減への寄与は別。"
                 "どの組も適切でなければ説明できないか判断保留を選ぶ。"
                 "Salesは売上高欄、OPは営業損益。")
        return ex.job("pairs_explain", guide, source, options)
    if name not in (*ALREADY, *ADDED):
        raise ValueError("対象外の再点検です")
    if name in ADDED:
        if not explanation or set(explanation) != data["rows"].keys():
            raise ValueError("説明を補う会社が一致しません")
        reply = {k: dict(v, **explanation[k]) for k, v in tests["reply"].items()}
        tests = dict(tests, reply=reply)
    original = trial.request(data["rows"], "added", "after", tests, reverse_after=name.endswith("_reverse"))
    return dict(original, name="pairs_"+name)


def analyze(data, rounds):
    if set(rounds) != set(STAGES):
        raise ValueError("説明の前後を確認できません")
    labels = data["rows"].keys()
    for name, group in rounds.items():
        job = ask(data, name, rounds["explain"])
        if (group.keys() != labels or ex.parsed(job, json.dumps(group)) != group
                or name != "explain" and trial.unsupported(group, "added", data["rows"])):
            raise ValueError("資料または選択肢にない確認先です")
    complete = dict(original=data["tests"]["after"], **rounds)
    rows = {}
    for k in labels:
        explanation = rounds["explain"][k]["照合する材料"]
        category = data["choices"][k][explanation]
        effect = {}
        for field in complete["original"][k]:
            old, new = ([complete[name][k][field] for name in items] for items in (ALREADY, ADDED))
            effect[field] = repeat.compare(old, new)
        rows[k] = dict(category=category, explanation=explanation, trigger=data["targets"].get(k), fields=effect)
    return rows


def examine(data, call):
    rounds = {}
    for name in STAGES:
        job = ask(data, name, rounds.get("explain"))
        role = "original" if name == "explain" else "peer"
        answers = ex.parsed(job, call(role, job))
        if (answers.keys() != data["rows"].keys()
                or name != "explain" and trial.unsupported(answers, "added", data["rows"])):
            return dict(state="held", stopped_at=name)
        rounds[name] = answers
    return dict(state="complete", rounds=rounds, rows=analyze(data, rounds))


def from_statement(before, previous, enriched):
    trial.summarize(before, previous)
    root, samples, settings, _ = before
    packets, omitted = {}, {}
    for d, (plan, group) in samples.items():
        original = previous[d]
        data = {}
        if group:
            if enriched["date"] != root.name or d not in enriched["packets"]:
                raise ValueError("以前の業績資料と対象日が一致しません")
            data = select(group, original, enriched["packets"][d]["evidence"])
        omitted[d] = {} if data else {label: "他の日" for label in group}
        spec = dict(date=d, initial=original["state"], prior=digest(original), plan=digest(plan),
                    models=list(priority.debate.MODELS), subjects=digest(data),
                    instructions=digest(GUIDE), held=digest(omitted[d]), orders=False, changes_priority=False)
        packets[d] = spec, data
    return root, packets, settings, omitted


def restore(before, previous, evidence):
    root = before[0]
    enriched = read(root.parents[2]/"publications"/"inputs"/(root.name+".json"))
    if evidence["source"] != digest(enriched) or any(
            plan["evidence"] != digest(evidence) for plan, _ in before[1].values()):
        raise ValueError("当初の資料と金額比較の版が異なります")
    return from_statement(before, previous, enriched)


def prepare(args):
    bundle = priority.prepare(args)
    decisions, fresh = priority.conduct(bundle)
    if fresh:
        raise ValueError("元の仮説と判断が必要です")
    priority.summarize(bundle[1], decisions)
    evidence = trial.source(bundle, args.snapshot.isoformat())
    study = trial.from_priority(bundle, decisions, evidence)
    previous, n = trial.conduct(study)
    if n:
        raise ValueError("元の議論が必要です")
    return restore(study, previous, evidence)


def required(samples):
    return sum(bool(row) for _, row in samples.values())*len(STAGES)


def conduct(bundle, limit=0, runner=None, progress=None):
    root, samples, settings, _ = bundle
    if limit > required(samples):
        raise ValueError("全対象の上限を超えています")
    return archive.run(root, samples, settings, limit, runner, None, progress, name=NAME,
                       instructions=GUIDE, per_day=len(STAGES), experiment=examine)


def summarize(bundle, results):
    _, samples, _, omitted = bundle
    if set(samples) != set(results) or set(samples) != set(omitted):
        raise ValueError("全対象日が必要です")
    counts, kinds = Counter(), Counter()
    totals = {}
    for d, (plan, data) in samples.items():
        result = results[d]
        if plan["held"] != digest(omitted[d]) or plan["subjects"] != digest(data):
            raise ValueError("選定と対象外の記録を確認してください")
        counts.update(omitted[d].values())
        if not data:
            if result["state"] != "not_applicable":
                raise ValueError("対象のない日の記録です")
            continue
        if (result["state"] != "complete" or result["date"] != d or result["protocol"] != digest(plan)
                or [(e["actor"], e["name"]) for e in result["logs"]]
                != [("original" if name == "explain" else "peer", "pairs_"+name) for name in STAGES]
                or any(lg["status"] != "completed" for lg in result["logs"])
                or analyze(data, result["rounds"]) != result["rows"]):
            raise ValueError("未実施、または元の主張や回答が異なります")
        counts.update(days=1, targets=len(data["targets"]), paired=len(data["rows"]))
        for row in result["rows"].values():
            if not row["trigger"]:
                continue
            kinds[row["category"]] += 1
            for field, values in row["fields"].items():
                total = totals.setdefault(field, Counter())
                total["same"] += values["consistent_same"]
                total["change"] += values["consistent_change"]
                total["varied"] += values["varied_blind"] or values["varied_shown"]
    return dict(counts=dict(counts), explanations=dict(kinds), fields={k: dict(v) for k, v in totals.items()})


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
    _, samples, settings, held = bundle
    print("照合の説明", sum(len(v["targets"]) for _, v in samples.values() if v), "他の日",
          sum(map(len, held.values())), "新規上限", required(samples), flush=True)
    if args.inspect:
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元のCLI設定と一致しません")
        for model in priority.debate.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def progress(day, result, n):
        print(day, result["state"], result.get("stopped_at", ""), "新規", n, flush=True)
    results, n = conduct(bundle, args.limit, runner, progress)
    print("今回の新規", n)
    if set(results) != set(samples) or any(r["state"] == "held" for r in results.values()):
        return 1
    print(summarize(bundle, results))
    print("同じ応答に根拠の組を補った差。優先の変更・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
