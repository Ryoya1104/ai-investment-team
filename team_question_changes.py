"""二つの変化を各社で独立に仮定し、両役の判断と相手の理由の読み取りを検査する。"""
from __future__ import annotations

from collections import Counter

from swing.forward import digest
import team_condition_finance as finance
import team_context_questions as context
import team_exchange as ex
import team_focus_trial as trials
from team_forward import stamp
import team_question_limits as previous
import team_reply_questions as first
from team_signals import describe

NAME = previous.ALTERNATE
STAGES = ("alone", "reverse", "self", "exchange")
LIMIT = len(STAGES)*len(first.ACTORS)
WEIGHT = ("主張の崩れ", "弱点の反転", "同じ重さ", "比較保留")
CHANGE = ("支持を弱める", "支持を変えない", "支持を強める", "判断保留")
WHY = ("仮説の根拠を失う", "弱点が残ると裏付けが乏しい", "弱点の反転で別の裏付けを得る",
       "同じ観測に依存", "期間の違い", "別の観点で代用できない", "材料不足")
ABSENT = "提示なし"
OPTIONS = {"主張が崩れたら": CHANGE, "弱点が反転したら": CHANGE, "重く見る変化": WEIGHT, "決め手": WHY,
           "相手が重く見る変化": (*WEIGHT, ABSENT), "相手の決め手": (*WHY, ABSENT)}
FIELDS = tuple(OPTIONS)[:4]
START = ("候補日の上昇仮説について、主張と指摘が成立する当初と比べて考える。"
         "二つの仮定は互いに独立。主張だけが崩れ弱点が残る場合、主張が続き弱点だけが反転する場合で、"
         "それぞれ支持をどう動かすか答える。仮定以外の要素の改善や新しい材料を想像しない。"
         "どちらの変化が判断に強く効くか、理由を最もよく表す決め手を一つ選ぶ。"
         "役に合わせて結論を固定せず、比較できなければ保留できる。"
         "相手の二つの欄には初回の相手の重みと決め手をそのまま記す。相手の初回がなければ両方とも提示なし。")
AGAIN = ("自分の初回を吟味して再回答する。相手の初回も示されている場合は、相手の重みと理由が"
         "それぞれの仮定でも成り立つかを検討する。相手の意見は新しい観測ではない。同意する必要はない。")
GUIDE = dict(parent=context.GUIDE, stages=STAGES, options=OPTIONS, start=START, again=AGAIN,
             target="all-compared", orders=False, changes_priority=False)


def guide(spec):
    return dict(GUIDE, finance=finance.GUIDE) if "financial_context" in spec else GUIDE


def panel(subjects):
    result = {}
    for label, row in subjects.items():
        claim, = row["主張"]
        focus, = row["指摘"]
        if (claim not in ex.CHECKS or focus not in ex.ANSWERS or claim == focus
                or row["見直す条件"] != ex.CHECKS[claim]):
            raise ValueError("見直す条件と当初の主張・弱点が異なります")
        support = "終値が今回突破した高値を上回る" if claim == "B1" else row["主張"][claim]
        result[label] = dict(候補時点=row,
                             主張だけ崩れる=[row["見直す条件"], row["指摘"][focus]],
                             弱点だけ反転=[support, describe(focus, 1, include_flat=True, forecast=True)])
    return result


def job(data, stage, actor, rounds):
    if not data or stage not in STAGES or actor not in first.ACTORS:
        raise ValueError("資料、段階、分析役を確認してください")
    peer, = [a for a in first.ACTORS if a != actor]
    items = {}
    again = stage in ("self", "exchange")
    for label, subject in data.items():
        row = items[label] = subject.copy()
        if again:
            for role, title in ((actor, "自分の初回"), (peer, "相手の初回")):
                if role == peer and stage != "exchange":
                    continue
                source = rounds["alone"][role][label]
                row[title] = {k: source[k] for k in FIELDS}
    prompt = first.ACTORS[actor]+"を担当。"+START+(AGAIN if again else "")
    use_finance = {finance.KEY in row for row in items.values()}
    if len(use_finance) != 1:
        raise ValueError("決算の補足の有無が揃っていません")
    options = OPTIONS
    if True in use_finance:
        prompt += finance.PROMPT
        options = {**OPTIONS, **finance.OPTIONS}
    return ex.job(stage, prompt, items, {k: options for k in items}, reverse=stage == "reverse")


def contrast(rounds, label, actor):
    peer, = [a for a in first.ACTORS if a != actor]
    initial, reverse, own, final = [rounds[k][actor][label] for k in STAGES]
    actual = rounds["alone"][peer][label]

    def reported(row):
        return row["相手が重く見る変化"], row["相手の決め手"]

    return dict(unseen=all(reported(row) == (ABSENT, ABSENT) for row in (initial, reverse, own)),
                read=reported(final) == (actual["重く見る変化"], actual["決め手"]),
                order=[k for k in FIELDS if initial[k] != reverse[k]],
                alone=[k for k in FIELDS if initial[k] != own[k]],
                exchange=[k for k in FIELDS if own[k] != final[k]])


def counts(data, rounds):
    result = Counter()
    for label in data:
        for actor in first.ACTORS:
            row = contrast(rounds, label, actor)
            result["responses"] += 1
            for key in ("unseen", "read", "order", "alone", "exchange"):
                result[key] += bool(row[key])
            result["quiet_controls"] += bool(row["read"] and row["unseen"] and row["exchange"]
                                             and not row["order"] and not row["alone"])
    return dict(result)


def study(data, call):
    rounds = {}
    for stage in STAGES:
        current = rounds[stage] = {}
        for actor in first.ACTORS:
            task = job(data, stage, actor, rounds)
            items = ex.parsed(task, call(actor, task))
            if set(items) != set(data):
                return dict(state="held", stopped_at=stage, actor=actor)
            current[actor] = items
    return dict(state="complete", rounds=rounds, counts=counts(data, rounds))


def prepare(args, prior=None, supplement=None):
    source = first.prepare(args) if prior is None else prior
    extended = context.prepare(args, prior=source) if supplement is None else supplement
    root, settings, tasks, reference, old, later = previous.prepare(args, prior=source, supplement=extended)
    day = reference["date"]
    base, _ = tasks[day]
    expanded = extended[2][day][1]
    data = panel(expanded or source[2][day][1])
    spec = dict(base)
    path = root/day/NAME/"protocol"/(day+".json")
    if data and finance.enabled(args, path):
        data, spec["financial_context"] = finance.attach(args, base, reference, data)
    spec.update(subjects=digest(data), instructions=digest(guide(spec)))
    return root, settings, {day: (spec, data)}, reference, old, later


def conduct(bundle, limit=0, runner=None):
    root, settings, packets, ref, old, later = bundle
    day = ref["date"]
    spec, data = packets[day]
    if (limit and not data or spec["baseline"] != digest(old) or spec["context"] != digest(later)
            or set(data) != set(spec["selection"])):
        raise ValueError("同じ会社と両役の元の回答を確認してください")
    if (root/day/previous.NAME).exists():
        raise ValueError("同じ資料で片方の観測を確認する検査を既に選んでいます")
    if any((finance.KEY in row) != ("financial_context" in spec) for row in data.values()):
        raise ValueError("決算の補足の設定と資料が異なります")
    results, fresh = trials.run(root, packets, settings, limit, runner, None, None,
                                name=NAME, instructions=guide(spec), per_day=LIMIT, experiment=study)
    result = results[day]
    if result["state"] == "complete":
        last = stamp((later if later["state"] == "complete" else old)["logs"][-1]["finished"])
        for entry in result["logs"]:
            start, end = stamp(entry["started"]), stamp(entry["finished"])
            if not last <= start <= end:
                raise ValueError("先の回答と検査の時刻が異なります")
            last = end
    return result, fresh
