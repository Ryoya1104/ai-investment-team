"""実測の主な反証で互いに問い、相手の答えを読む前後の判断と限界を確認する。"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_exchange as ex
import team_first_reply as first
import team_focus_trial as running
import team_session

NAME = "reply-questions"
ACTORS = {"original": "上昇仮説の支持を検討する側", "peer": "反証を検討する側"}
STAGES = ("alone", "repeat", "reverse", "answer", "self", "exchange")
LIMIT = len(ACTORS)*len(STAGES)
WEIGH = ("懸念を重視・主張の持続が疑わしい", "懸念を重視・裏付けが弱い",
         "切り分ける・期間が異なる", "切り分ける・観点が異なる",
         "保留・相対的な重みが不明", "保留・材料が不足")
DEFEND = "懸念の重みを下げる・"
LACK = ("持続性の確認", "異なる期間の比較", "別の観点からの裏付け", "両者の重みの比較", "資料の不足")
NEXT = ("当初の主張", "弱点", "両方", "別資料", "選べない")
QUESTIONS = {
    "この弱点は、上昇仮説の何を疑わせるか。":
        ("持続性を疑う", "裏付けの強さを疑う", "別の論点とみる", "判断できない"),
    "主張と指摘のどちらの変化で見方を改めるか。":
        ("主張の条件が崩れた時", "指摘が改善した時", "両方の変化を見た時", "この二つでは判断できない"),
    "この材料から強さの持続をどう見るか。":
        ("持続の方を重視する", "一時的な動きを警戒する", "持続するか区別できない"),
    "反論候補を考慮しても、弱点を重視するか。":
        ("重視する", "懸念の重みは下がる", "別に確認する", "重みを決められない"),
}
GENERAL = ("資料は候補日の比較だけ。主張は上昇仮説を支える事実、指摘はそれに対する主な弱点。"
           "主張と指摘は同時に成立している。反論候補は別の観測であり弱点を解消する証拠とは限らない。"
           "懸念の重みを下げる場合のみ、何が補うかを示す候補を一つ選ぶ。"
           "主張が同じままでも指摘が残り得る。仮説を守る義務も反論する義務もない。"
           "どの見方か、解けていない問題のうち最も重要なもの、次に優先する確認先を選ぶ。")
START = "相手の意見を知らない状態で自分の判断に重要な問いを一つ相手に向ける。"
ANSWER = "相手から届いた問いに答える。他人の判定を想像せず、観測の範囲で答える。"
REVIEW = ("自分の回答までを踏まえ再検討する。自分の問いに対する相手の回答が示されていれば、"
          "何を説明して何が残るかを考える。相手の意見は新しい観測ではなく、合わせる必要はない。")
GUIDE = dict(actors=ACTORS, stages=STAGES, claims=WEIGH, defend=DEFEND, missing=LACK, next=NEXT,
             questions=QUESTIONS, general=GENERAL, start=START, answer=ANSWER, review=REVIEW,
             exclude={"B1": ["T1"]}, changes_priority=False, orders=False)


def panel(data, entries):
    result = {}
    if data and set(data["cases"]) != set(entries):
        raise ValueError("対応づけた対象と会社が一致しません")
    for label, item in entries.items():
        if item["status"] != "compared":
            continue
        claim, key = item["claim"], item["focus"]
        topic, case = data["topics"][label], data["cases"][label]
        if (topic["強気"] != claim or claim not in ex.positives(case)
                or key not in ex.objections(case) or key not in topic["論点"]):
            raise ValueError("初回の主張・指摘が異なります")
        candidates = [k for k in ex.ANSWERS[key] if k != claim and case["signs"].get(k) == 1]
        if candidates+[ex.SKIP] != item["choices"]:
            raise ValueError("当初の反論に使える材料が変わりました")
        available = [k for k in candidates if k not in GUIDE["exclude"].get(claim, ())]
        flags = {"決算の比較上の注意": ex.observation(case, "F5")} if "F5" in case["signs"] else {}
        result[label] = dict(主張={claim: ex.observation(case, claim)},
                             指摘={key: ex.observation(case, key)},
                             反論候補={k: ex.observation(case, k) for k in available},
                             見直す条件=ex.CHECKS[claim], 弱点の再確認=topic["論点"][key],
                             資料の不足=ex.pack(case)["不足"], **flags)
    return result


def job(subjects, stage, actor, records):
    if not subjects or stage not in STAGES or actor not in ACTORS:
        raise ValueError("担当・対象・試行の段階を確認してください")
    opposite, = [k for k in ACTORS if k != actor]
    items, options = {}, {}
    solo = stage in STAGES[:3]
    instruction = GENERAL + (START if solo else ANSWER if stage == "answer" else REVIEW)
    for k, row in subjects.items():
        sample = items[k] = row.copy()
        views = [*WEIGH, *(DEFEND+t for t in row["反論候補"])]
        opts = options[k] = dict(見方=views, 残る問題=LACK, 次の確認=NEXT)
        if solo:
            opts["相手への問い"] = list(QUESTIONS)[:4 if row["反論候補"] else 3]
            continue
        mine = records["alone"][actor][k]
        ask = records["alone"][opposite][k]["相手への問い"]
        sample.update(自分の初回=mine, 相手からの問い=ask)
        if stage == "answer":
            opts["問いへの回答"] = QUESTIONS[ask]
        else:
            sample["自分の回答"] = records["answer"][actor][k]
            if stage == "exchange":
                reply = records["answer"][opposite][k]["問いへの回答"]
                if reply not in QUESTIONS[mine["相手への問い"]]:
                    raise ValueError("ほかの問いへの回答が混入しました")
                sample["自分の問いに対する相手の回答"] = reply
    return ex.job(stage, ACTORS[actor]+"を担当。"+instruction, items, options, reverse=stage == "reverse")


def study(subjects, call):
    records = {}
    for stage in STAGES:
        segment = records[stage] = {}
        for actor in ACTORS:
            request = job(subjects, stage, actor, records)
            result = ex.parsed(request, call(actor, request))
            if set(result) != set(subjects):
                return dict(state="held", stopped_at=stage, actor=actor)
            segment[actor] = result
    return dict(state="complete", rounds=records, counts=summary(subjects, records))


def summary(subjects, records):
    tally = Counter()
    for label in subjects:
        for actor in ACTORS:
            items = [records[k][actor][label] for k in STAGES]
            a, b, c, response, self_check, exchange = items
            tally["positions"] += 1
            tally["repeat"] += a["見方"] != b["見方"]
            tally["reverse"] += a["見方"] != c["見方"]
            tally["ask_unstable"] += len({r["相手への問い"] for r in (a, b, c)}) > 1
            tally["reply"] += response["見方"] != a["見方"]
            tally["self"] += self_check["見方"] != response["見方"]
            for field in ("見方", "残る問題", "次の確認"):
                tally[field] += self_check[field] != exchange[field]
            if self_check["見方"] != exchange["見方"] and len({r["見方"] for r in items[:-1]}) == 1:
                tally["only_exchange"] += 1
    return dict(tally)


def prepare(args):
    if not args.input:
        raise ValueError("第4版の実測または同時点での補足を指定してください")
    root, settings, packets, _, reference = first.examine(args)
    day = reference["date"]
    team_session.fixed(root/"first-reply", day, reference, False)
    base, material = packets[day]
    subjects = panel(material, reference["daily"][day].get("rows", {}))
    spec = dict(date=day, mode=reference["mode"], source=base["source"], baseline=digest(reference),
                initial=base["initial"], subjects=digest(subjects), models=base["models"],
                instructions=digest(GUIDE), orders=False, changes_priority=False)
    return root, settings, {day: (spec, subjects)}, reference


def conduct(bundle, limit=0, runner=None):
    root, settings, packets, reference = bundle
    day = reference["date"]
    if limit and not packets[day][1]:
        raise ValueError("主な反証のない日に依頼できません")
    results, fresh = running.run(root, packets, settings, limit, runner, None, None,
                                 name=NAME, instructions=GUIDE, per_day=LIMIT, experiment=study)
    return results[day], fresh


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    first.check.options(parser)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    args = parser.parse_args(argv)
    first.check.check(parser, args)
    if not args.input or not 0 <= args.limit <= LIMIT or args.limit and (args.inspect or not args.codex):
        parser.error("実測または補足を指定。事前確認は上限0。新規の依頼には公式CLIが必要です")
    bundle = prepare(args)
    _, settings, packets, reference = bundle
    day = reference["date"]
    n = len(packets[day][1])
    print(day, reference["mode"], "対象", n, "社　新規の最大", LIMIT if n else 0, flush=True)
    if args.inspect:
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元のCLI設定と一致しません")
        for model in first.check.debate.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, task):
            return chatgpt_research.infer(exe, model, task)

    result, fresh = conduct(bundle, args.limit, runner)
    print(result["state"], result.get("stopped_at", ""), "新規", fresh, result.get("counts", {}))
    print("追加の対話。元の議論・登録・優先の変更・注文なし")
    return int(result["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
