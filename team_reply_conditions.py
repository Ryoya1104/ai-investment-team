"""二つの観測のどちらが変わると評価を見直すかを相互に問い直す。"""
from __future__ import annotations

import argparse
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_deliberation as debate
import team_deliberation_cross as baseline
import team_exchange as ex
import team_focus_trial
import team_rebuttal as tests
import team_reply_pairs as pairs
from team_signals import describe

NAME = "pair-conditions"
ACTORS = {"original": "強気", "peer": "弱気"}
ORDERS = ("forward", "reverse")
STAGES = ("solo", "challenge", "control", "answer")
LIMIT = len(ACTORS)*len(ORDERS)*len(STAGES)
SCENES = {"継続": (-1, 1), "弱点だけ反転": (1, 1), "支えだけ反転": (-1, -1), "両方反転": (1, -1)}
WEIGHT = ["補強", "中立", "弱める", "判定困難"]
WATCH = ["指摘側", "支え側", "両方", "保留"]
TEST = ["片方の変化を過大視していないか", "残る弱点を軽く見ていないか",
        "残る強さを軽く見ていないか", "一時点だけで持続を想定していないか",
        "同じ日足を独立した裏付けと見ていないか", "この2点だけで判断できるか"]
RULES = ("相手と一致させる必要はない。強気仮説は当時の観測から考えた今後数週間の上昇仮説。"
         "決めるのは仮説全体の採否ではなく、指摘と支えの2点を合わせた場合の仮説への重み。"
         "候補時点と今後の仮定は区別する。今後の欄は実際に起きたことではない。"
         "それ以外の材料を付け足さずに比べる。各仮定は同じ将来の1日だけの観測で、他の仮定とつなげない。"
         "当初の根拠と指標が重なっても独立の票にしない。比較方向は値上がりの保証ではない。")
ANSWERS = ("資料から、元の指摘の比較と、別の支えの比較を直接示す引用をそれぞれ選ぶ。"
           "先に確かめる方を次の確認に選ぶ。各仮定では、その二つの関係が観測されたら仮説を補強するか、"
           "弱めるか、中立か、判断できないか。根拠が足りない場合は判定困難。")
INQUIRY = ("相手の初回について、再確認したい仮定と、そこで問い返す点を一つずつ選ぶ。"
           "仮定の取り違えや、一方だけに依存していないかを考える。")
GUIDE = dict(roles=ACTORS, order=list(ORDERS), stages=list(STAGES), scenes=SCENES, weight=WEIGHT,
             watch=WATCH, test=TEST, rules=RULES, answers=ANSWERS, inquiry=INQUIRY)


def prepare(cases, record):
    subjects, excluded = {}, {}
    topics = record["topics"]
    for label, topic in topics.items():
        case = cases[label]
        claim = topic["強気"]
        if claim not in ex.CHECKS or case["signs"].get(claim) != 1:
            raise ValueError("強気の主張を照合できません")
        for left in topic["論点"]:
            key = label+"_"+left
            answer = record["rounds"]["response"][key]["応答"]
            if not answer.startswith(pairs.team_dialogue.REPLY):
                continue
            right = pairs.support(left, answer, claim, case)
            if any(topic["根拠資料"][k] != ex.observation(case, k) for k in (claim, left, right)):
                raise ValueError("最初の議論が引用した内容と異なります")
            if left.startswith("F"):
                excluded[key] = right
                continue
            sources = sorted((claim, left, right), key=lambda k: digest([key, k]))
            ids = dict(zip(sources, ("甲", "乙", "丙"), strict=True))
            subjects[key] = dict(label=label, claim=claim, left=left, right=right, ids=ids,
                                 evidence={ids[k]: ex.observation(case, k) for k in sources})
    return subjects, excluded


def scene(material, key):
    a, b = SCENES[key]
    return [describe(material[k], sign, include_flat=True) for k, sign in [("left", a), ("right", b)]]


def valid(item, answer):
    return (answer["指摘の引用"] == item["ids"][item["left"]]
            and answer["支えの引用"] == item["ids"][item["right"]])


def other(actor):
    return "peer" if actor == "original" else "original"


def job(panel, actor, order, stage, previous):
    reverse = order == "reverse"
    name = f"{order}_{stage}"
    inputs, options = {}, {}
    hypothesis = list(SCENES)[::-1] if reverse else list(SCENES)
    for key, item in panel.items():
        ids = item["ids"]
        data = dict(資料=item["evidence"], 仮説の出発点=ids[item["claim"]],
                    指摘の比較=tests.CHECK[item["left"]], 支えの比較=tests.CHECK[item["right"]],
                    今後の仮定={k: scene(item, k) for k in hypothesis})
        if stage != "solo":
            data["自分の初回"] = previous["solo"][actor][key]
        if stage in ("challenge", "answer"):
            data["相手の初回"] = previous["solo"][other(actor)][key]
        if stage == "answer":
            data["相手からの質問"] = previous["challenge"][other(actor)][key]
        if stage == "challenge":
            options[key] = {"仮定": list(SCENES), "問い": TEST}
        else:
            sources = [*item["evidence"], "資料なし"]
            options[key] = dict(指摘の引用=sources, 支えの引用=sources, 次の確認=WATCH,
                                **{k: WEIGHT for k in hypothesis})
        inputs[key] = data
    guide = ACTORS[actor]+"を担当。"+RULES+(INQUIRY if stage == "challenge" else ANSWERS)
    if stage in ("control", "answer"):
        guide += "初回の内容を再点検し、質問があればその仮定を特に吟味する。理由がなければ変えない。"
    return ex.job(name, guide, inputs, options, reverse=reverse)


def study(panel, call):
    recorded = {}
    for order in ORDERS:
        rounds = recorded[order] = {}
        for stage in STAGES:
            group = rounds[stage] = {}
            for actor in ACTORS:
                req = job(panel, actor, order, stage, rounds)
                answers = group[actor] = ex.parsed(req, call(actor, req))
                bad = [k for k, item in panel.items() if k not in answers or
                       stage != "challenge" and not valid(item, answers[k])]
                if bad:
                    return dict(state="held", stopped_at=actor+"_"+req["name"], issues=bad, rounds=recorded)
    return dict(state="complete", rounds=recorded)


def inspect(args):
    folder = debate.team_inputs.private_folder(args.folder)
    inputs, settings, source = debate.live(args, folder)
    day = source["date"]
    root = folder / "reconsider" / day
    _, previous = baseline.prepare(root, inputs, settings)
    result = previous[day]
    cases = inputs[day][1]["cases"]
    panel, excluded = prepare(cases, result)
    spec = dict(date=day, version=1, baseline=digest(result), source=inputs[day][0]["source"],
                initial=result["state"], models=list(debate.MODELS), instructions=digest(GUIDE),
                subjects=digest(panel), excluded=excluded, orders=False, changes_priority=False)
    return root, settings, spec, panel, result, cases


def evaluate(bundle, limit=0, runner=None):
    root, settings, spec, panel, *_ = bundle
    if not panel and limit:
        raise ValueError("対象がないため新規の依頼はできません")
    day = spec["date"]
    records, count = team_focus_trial.run(root, {day: (spec, panel)}, settings, limit, runner, None, None,
                                          name=NAME, instructions=GUIDE, per_day=LIMIT, experiment=study)
    return records[day], count


def options(parser):
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--revised", type=Path)
    parser.add_argument("--folder", type=Path, required=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    options(parser)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    args = parser.parse_args(argv)
    if not 0 <= args.limit <= LIMIT or args.limit and (args.inspect or not args.codex):
        parser.error("確認は上限0。新規の実行には公式CLIと上限を指定してください")
    bundle = inspect(args)
    _, settings, spec, panel, *_ = bundle
    print("日足の組", len(panel), "別の開示が必要", len(spec["excluded"]), "初回の上限", LIMIT if panel else 0)
    if args.inspect:
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("当初のChatGPTの設定・公式CLIの版と異なります")
        for model in debate.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, request):
            return chatgpt_research.infer(exe, model, request)

    result, count = evaluate(bundle, args.limit, runner)
    print(spec["date"], result["state"], result.get("stopped_at", ""), "新規", count)
    print("条件を変えた事後の研究。優先・当初の登録を変更しません")
    return int(result["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
