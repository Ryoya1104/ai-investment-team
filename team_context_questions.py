"""当日の値動きの説明だけを足し、同じ役・同じ選択肢での応答と問いの変化を照合する。"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_focus_trial
import team_reply_context as context
import team_reply_questions as questions
import team_session
from team_signals import direction

NAME = "context-questions"
CHANGE = {-1: "下落", 0: "変わらず", 1: "上昇"}
VOLUME = {-1: "下回る", 0: "同水準", 1: "上回る"}
SLOPE = {-1: "低下", 0: "横ばい", 1: "上昇"}
FIELDS = ("見方", "残る問題", "次の確認", "相手への問い")
GUIDE = dict(base=questions.GUIDE, change=CHANGE, volume=VOLUME, slope=SLOPE,
             fields=FIELDS, include="T5,B2,T3", orders=False, changes_priority=False)


def notes(subject, measurements):
    keys = set(subject["主張"]) | set(subject["指摘"]) | set(subject["反論候補"])
    if not keys.intersection({"T3", "T5", "B2"}):
        return {}
    extra = {"実測": "当日の終値は前日比で"+CHANGE[measurements["move"]]}
    if "T5" in keys:
        earlier = measurements["other19"]["ratio"]
        if earlier is None:
            statement = "上昇日とその他の日の平均出来高を比較できない"
        else:
            verb = VOLUME[direction(earlier, 1)]
            statement = ("上昇日の平均出来高は下落・変わらずの日と同水準" if verb == "同水準"
                         else "上昇日の平均出来高は下落・変わらずの日の平均を"+verb)
        extra["当日を含む20日から当日だけを外した残り19日"] = statement
    if "T3" in keys:
        extra["仮定（実績とは別）"] = ("期間を変えず当日終値だけを前日終値と同じにすると、"
                            "25日線は5日前比で"+SLOPE[direction(measurements["revised"])])
    return extra


def augment(subjects, records, measures):
    if measures.keys() != records.keys():
        raise ValueError("比較資料が同じ会社ではありません")
    expanded, changed = {}, []
    for k, subject in subjects.items():
        item = records[k]
        if (measures[k]["code"] != item["code"] or item["status"] != "compared" or
                item["claim"] not in subject["主張"] or item["focus"] not in subject["指摘"]):
            raise ValueError("主張と当時の会社・弱点が異なります")
        detail = notes(subject, measures[k])
        expanded[k] = subject.copy()
        if detail:
            expanded[k]["当日についての補足"] = detail
            changed.append(k)
    return expanded, changed


def comparison(before, after):
    if len(before) != 3 or len(after) != 3:
        raise ValueError("同文・逆順のいずれかがありません")
    if len(set(before)) != 1 or len(set(after)) != 1:
        return "varied"
    return "same" if before[0] == after[0] else "changed"


def inspect(affected, original, supplement):
    if not affected:
        return {}
    report = {}
    for label in affected:
        actors = report[label] = {}
        for role in questions.ACTORS:
            first = [original["rounds"][s][role][label] for s in questions.STAGES]
            second = [supplement["rounds"][s][role][label] for s in questions.STAGES]
            status = {k: comparison([a[k] for a in first[:3]], [b[k] for b in second[:3]]) for k in FIELDS}
            actors[role] = dict(independent=status,
                                end=[k for k in FIELDS[:3] if first[-1][k] != second[-1][k]],
                                exchange=[k for k in FIELDS[:3] if second[-2][k] != second[-1][k]])
    return report


def verify(tasks, old):
    for stage in questions.STAGES[:3]:
        for actor in questions.ACTORS:
            job = questions.job(tasks, stage, actor, {})
            original = {k: {a: b for a, b in v.items() if a != "当日についての補足"} for k, v in tasks.items()}
            previous = questions.job(original, stage, actor, {})
            log, = [h for h in old["logs"] if h["actor"] == actor and h["name"] == stage]
            if log["request"] != digest(previous) or previous["schema"] != job["schema"]:
                raise ValueError("補足前と異なる依頼・選択肢が含まれています")


def prepare(args, prior=None):
    bundle = questions.prepare(args) if prior is None else prior
    root, settings, packets, reference = bundle
    day = reference["date"]
    old, n = questions.conduct(bundle)
    if n or old["state"] not in ("complete", "not_applicable"):
        raise ValueError("補足前の相互質問が完了していません")
    folder, prices = context.examine(args)
    if (root != folder or day != prices["date"] or prices["mode"] != reference["mode"]
            or reference["original"] != prices["source"]):
        raise ValueError("補足前と同じ時点・銘柄の資料を用いてください")
    team_session.fixed(root/"reply-context", day, prices, False)
    base, subjects = packets[day]
    expanded, affected = augment(subjects, reference["daily"][day]["rows"], prices["daily"][day])
    if not affected:
        expanded = {}
    else:
        verify(expanded, old)
    spec = dict(date=day, mode=base["mode"], initial=old["state"], source=base["source"],
                baseline=digest(old), prices=digest(prices), affected=affected,
                subjects=digest(expanded), models=base["models"], instructions=digest(GUIDE),
                orders=False, changes_priority=False)
    return root, settings, {day: (spec, expanded)}, reference, old, prices


def conduct(bundle, limit=0, runner=None):
    root, settings, packets, reference, old, _ = bundle
    day = reference["date"]
    spec, tasks = packets[day]
    if limit and not tasks:
        raise ValueError("補足がないため依頼できません")
    if spec["baseline"] != digest(old):
        raise ValueError("元の回答が異なります")
    results, fresh = team_focus_trial.run(root, packets, settings, limit, runner, None, None, name=NAME,
                                          instructions=GUIDE, per_day=questions.LIMIT, experiment=questions.study)
    result = results[day]
    if result["state"] == "complete":
        return result, fresh, inspect(spec["affected"], old, result)
    return result, fresh, {}


def counts(pairs):
    values = [v for sides in pairs.values() for v in sides.values()]
    independent = {k: dict(Counter(r["independent"][k] for r in values)) for k in FIELDS}
    return dict(independent=independent, final_difference=sum("見方" in v["end"] for v in values),
                partner_difference=sum("見方" in v["exchange"] for v in values))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    context.source.options(parser)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    args = parser.parse_args(argv)
    context.source.check(parser, args)
    if not args.input or not 0 <= args.limit <= questions.LIMIT or args.limit and (args.inspect or not args.codex):
        parser.error("実測または補足を指定。事前確認は上限0。新規の依頼には公式CLIが必要です")
    bundle = prepare(args)
    _, settings, packets, reference, _, _ = bundle
    day = reference["date"]
    n = len(packets[day][1])
    print(day, reference["mode"], "同時に提示", n, "社　補足", len(packets[day][0]["affected"]), "社　新規の最大", questions.LIMIT if n else 0, flush=True)
    if args.inspect:
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元のCLI設定と一致しません")
        for model in context.source.debate.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, task):
            return chatgpt_research.infer(exe, model, task)

    result, fresh, pairs = conduct(bundle, args.limit, runner)
    print(result["state"], result.get("stopped_at", ""), "新規", fresh, counts(pairs))
    print("期間と当日の違いの補足。元の議論・登録・優先の変更・注文なし")
    return int(result["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
