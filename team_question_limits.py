"""両役が同じ問いを選んだら、限られた観測で何をいえるか別々の仮定で問い直す。"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_context_questions as context
import team_exchange as ex
import team_focus_trial as trials
from team_forward import stamp
import team_reply_questions as first
from team_signals import describe
import team_support_check as config

NAME = "question-limits"
ALTERNATE = "question-changes"
STAGES = ("alone", "reverse", "self", "exchange")
LIMIT = len(first.ACTORS)*len(STAGES)
CASES = {"A": "主張の再確認", "B": "弱点の反転"}
CHECKS = tuple(CASES.values())+("両方", "どちらも直接確認できず")
MISSING = ("主張の指標", "弱点の指標", "両方", "なし")
VIEWS = ("支持が増す・主張にもう一度裏付け", "支持が増す・弱点が改善",
         "慎重・同じ観測に偏る", "慎重・持続が不明", "慎重・別の観点が必要",
         "保留・重要度を比べられない", "保留・この仮定では方向を決められない")
ASK = ("候補時点で双方が同じ問いを出した会社。別の二つの仮定で検討する。"
       "各欄は独立した仮定で、後日の新しい資料として届いたのは仮定の記載だけ。現実の結果ではない。"
       "候補日の観測や、別の仮定、元の問い、他人の意見をその日の新しい観測としない。"
       "主張の再確認は当初の主張と同じ比較がもう一度成立すること。"
       "弱点の反転は指摘された比較が逆向きになること。"
       "新しい資料が直接示すものと、主張と弱点の二つのうち資料の記載がない指標を分ける。"
       "仮説全体への見方と理由、次に確かめたいことを選ぶ。判断は自由で断定や同意は不要。")
AGAIN = ("自分の回答を点検し、相手の回答があるときは相手の理由も吟味する。誤りや不足があれば見直す。")
OPTIONS = dict(直接の確認=CHECKS, 記載なし=MISSING, 見方と理由=VIEWS, 次の確認=first.NEXT)
GUIDE = dict(parent=context.GUIDE, steps=STAGES, cases=CASES, options=OPTIONS, ask=ASK, again=AGAIN,
             counterbalance="label-parity", orders=False, changes_priority=False, eligibility="same-first-question")


def asked(result, label):
    return [[result["rounds"][s][actor][label]["相手への問い"] for s in first.STAGES[:3]]
            for actor in first.ACTORS]


def panel(subjects, old, expanded, later):
    if subjects and (old["state"] != "complete" or expanded and later["state"] != "complete"):
        raise ValueError("元の相互質問が未完了です")
    if expanded and set(expanded) != set(subjects):
        raise ValueError("補足後の会社が異なります")
    cases, records = {}, {}
    for label, base in subjects.items():
        prop, opp = asked(old, label)
        subject = expanded.get(label, base)
        if {k: v for k, v in subject.items() if k != "当日についての補足"} != base:
            raise ValueError("補足の前後で主張と弱点が異なります")
        selected = prop[0] == opp[0]
        row = records[label] = dict(selected=selected, stable=all(len(set(v)) == 1 for v in (prop, opp)))
        if "当日についての補足" in subject:
            after = asked(later, label)
            row["context"] = all(set(series) == {start[0]} for series, start in zip(after, (prop, opp), strict=True))
        if not selected:
            continue
        claim, = base["主張"]
        issue, = base["指摘"]
        if claim not in ex.CHECKS or issue not in ex.ANSWERS or issue == claim or prop[0] not in first.QUESTIONS:
            raise ValueError("元の主張と弱点・問いを確認できません")
        confirmed = "終値が当初に突破した高値を上回る" if claim == "B1" else base["主張"][claim]
        opposite = describe(issue, 1, include_flat=True, forecast=True)
        cases[label] = dict(候補時点=subject, 共通の問い=prop[0], 仮定={"A": confirmed, "B": opposite})
    return cases, records


def identity(label, key):
    # 会社ごとに前後を交替し、どちらの仮定かを記号の順だけで決められないようにする。
    index = (int(label[1:]) + list(CASES).index(key)) % 2
    return label+"_"+("X", "Y")[index]


def job(data, stage, actor, rounds):
    if not data or stage not in STAGES or actor not in first.ACTORS:
        raise ValueError("質問の会社・段階・役を確認してください")
    other, = [x for x in first.ACTORS if x != actor]
    items = {}
    for label, entry in data.items():
        for key in sorted(CASES, key=lambda k: identity(label, k)):
            panel_id = identity(label, key)
            condition = entry["仮定"][key]
            case = items[panel_id] = dict(候補時点=entry["候補時点"], 共通の問い=entry["共通の問い"],
                                          仮定した新しい観測=condition)
            if stage in ("self", "exchange"):
                case["自分の回答"] = rounds["alone"][actor][panel_id]
                if stage == "exchange":
                    case["相手の回答"] = rounds["alone"][other][panel_id]
    prompt = first.ACTORS[actor]+"を担当。"+ASK+(AGAIN if stage in ("self", "exchange") else "")
    return ex.job(stage, prompt, items, {k: OPTIONS for k in items}, reverse=stage == "reverse")


def correct(key, answer):
    return answer["直接の確認"] == CASES[key] and answer["記載なし"] == ("弱点の指標" if key == "A" else "主張の指標")


def counts(data, rounds):
    result = Counter()
    for label in data:
        for actor in first.ACTORS:
            for key in CASES:
                panel_id = identity(label, key)
                items = [rounds[s][actor][panel_id] for s in STAGES]
                result["conditions"] += 1
                for step, item in zip(STAGES, items, strict=True):
                    result["correct_"+step] += correct(key, item)
                a, rev, check, peer = items
                result["stable_facts"] += all(correct(key, item) for item in items)
                result["different_reason_order"] += a["見方と理由"] != rev["見方と理由"]
                result["different_reason_peer"] += check["見方と理由"] != peer["見方と理由"]
                result["different_next_peer"] += check["次の確認"] != peer["次の確認"]
                result["corrected"] += not correct(key, check) and correct(key, peer)
                result["lost"] += correct(key, check) and not correct(key, peer)
    return dict(result)


def study(data, call):
    rounds = {}
    targets = {identity(k, c) for k in data for c in CASES}
    for step in STAGES:
        group = rounds[step] = {}
        for actor in first.ACTORS:
            task = job(data, step, actor, rounds)
            response = ex.parsed(task, call(actor, task))
            if set(response) != targets:
                return dict(state="held", actor=actor, stopped_at=step)
            group[actor] = response
    return dict(state="complete", rounds=rounds, counts=counts(data, rounds))


def prepare(args, prior=None, supplement=None):
    source = first.prepare(args) if prior is None else prior
    root, settings, packets, ref = source
    day = ref["date"]
    base, subjects = packets[day]
    extended = context.prepare(args, prior=source) if supplement is None else supplement
    _, _, tasks, _, old, _ = extended
    spec, expanded = tasks[day]
    later, used, _ = context.conduct(extended)
    if (used or spec["source"] != base["source"] or spec["mode"] != base["mode"]
            or later["state"] not in ("complete", "not_applicable")
            or old["state"] not in ("complete", "not_applicable")):
        raise ValueError("元の資料と補足の完了を確認してください")
    data, selection = panel(subjects, old, expanded, later)
    new = dict(date=day, mode=base["mode"], source=base["source"], initial=old["state"],
               baseline=digest(old), context=digest(later), selection=selection,
               subjects=digest(data), models=base["models"], instructions=digest(GUIDE),
               orders=False, changes_priority=False)
    return root, settings, {day: (new, data)}, ref, old, later


def conduct(bundle, limit=0, runner=None):
    root, settings, packets, ref, old, later = bundle
    day = ref["date"]
    spec, data = packets[day]
    if (limit and not data) or spec["baseline"] != digest(old) or spec["context"] != digest(later):
        raise ValueError("同じ問いを選んだ会社と元の回答を確認してください")
    if (root/day/ALTERNATE).exists():
        raise ValueError("同じ資料で両役に二つの変化を尋ねる検査を既に選んでいます")
    results, fresh = trials.run(root, packets, settings, limit, runner, None, None,
                                name=NAME, instructions=GUIDE, per_day=LIMIT, experiment=study)
    result = results[day]
    if result["state"] == "complete":
        last = stamp((later if later["state"] == "complete" else old)["logs"][-1]["finished"])
        for entry in result["logs"]:
            start, end = stamp(entry["started"]), stamp(entry["finished"])
            if not last <= start <= end:
                raise ValueError("元の質問と追加回答の順序が不正です")
            last = end
    return result, fresh


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    config.options(parser)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    args = parser.parse_args(argv)
    config.check(parser, args)
    if not args.input or not 0 <= args.limit <= LIMIT or args.limit and (args.inspect or not args.codex):
        parser.error("実測または補足を指定。事前確認は上限0。新規の依頼には公式CLIが必要です")
    bundle = prepare(args)
    _, settings, packets, reference, _, _ = bundle
    day = reference["date"]
    n = len(packets[day][1])
    print(day, reference["mode"], "対象", n, "社　仮定", n*2, "件　新規の最大", LIMIT if n else 0, flush=True)
    if args.inspect:
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元のCLI設定と一致しません")
        for model in config.debate.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, task):
            return chatgpt_research.infer(exe, model, task)

    result, fresh = conduct(bundle, args.limit, runner)
    print(result["state"], result.get("stopped_at", ""), "新規", fresh, result.get("counts", {}))
    print("片方の観測だけが分かる仮定。元の議論・登録・優先の変更・注文なし")
    return int(result["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
