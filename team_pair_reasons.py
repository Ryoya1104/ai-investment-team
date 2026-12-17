"""相殺の判断と、判断に必要な材料が不足する場合を仮定ごとに区別する。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_exchange as ex
import team_focus_trial
import team_reply_conditions as base

NAME = "pair-reasons"
STAGES = ("repeat", "defined", "separate", "self", "exchange")
LIMIT = len(base.ORDERS)*len(base.ACTORS)*len(STAGES)
MEANING = ("中立は二つの影響が相殺する、またはどちらも影響しないと判断できる場合。"
           "影響の強さが分からず相殺を認定できない場合や、この二つで仮説への影響を判定できない場合は判定困難。")
SIGN = {(-1, 1): "支え側だけ上", (1, 1): "どちらも上", (-1, -1): "どちらも下", (1, -1): "指摘側だけ上"}
REASONS = {
    "補強": ("指摘側の改善を重視", "支え側の強さを重視", "二つを合わせて支持"),
    "中立": ("相殺する", "どちらも影響しない"),
    "弱める": ("指摘側の弱さを重視", "支え側の弱さを重視", "二つを合わせて弱い"),
    "判定困難": ("相対的な重みが分からない", "持続が不明", "価格の方向を示せない", "ほかの裏付けが足りない"),
}
WEIGHTS = {k+"・"+why: k for k, rows in REASONS.items() for why in rows}
NEXT = ["指摘の再観測", "支えの再観測", "両方を再観測", "当初の主張の見直し条件", "別の材料を要する", "保留"]
DETAILS = ("指摘・支えをそれぞれ候補時点の資料から直接引用する。今後の各仮定で、"
           "比較の上下と仮説への影響を分け、観測、評価と理由、次に優先する確認先を選ぶ。"
           "上は比較対象より高い・多い・上昇、下は低い・少ない・低下。"
           "指摘側は当初の弱点を示した指標、支え側はその時の反論が挙げた別の指標。"
           "比較方向と仮説への影響が一致するとは限らない。")
REVIEW = ("自分の答えを再確認。相手の答えが表示されれば理由も読み、同意を強制せず、必要な点だけ見直す。"
          "他人の見方自体を新しい証拠として数えない。")
GUIDE = dict(initial=base.GUIDE, stages=list(STAGES), meaning=MEANING, sign=list(SIGN.values()),
             weights=list(WEIGHTS), next=NEXT, details=DETAILS, review=REVIEW)


def check(entry, answer, stage):
    if not base.valid(entry, answer):
        return False
    if stage not in ("repeat", "defined"):
        for k, (a, b) in base.SCENES.items():
            if answer[k+"の観測"] != SIGN[a, b]:
                return False
            reason = answer[k+"の評価"]
            if reason not in WEIGHTS:
                return False
            if ((reason.endswith("指摘側の改善を重視") and a != 1)
                    or (reason.endswith("指摘側の弱さを重視") and a != -1)
                    or (reason.endswith("支え側の強さを重視") and b != 1)
                    or (reason.endswith("支え側の弱さを重視") and b != -1)):
                return False
    return True


def weight(row, scene):
    return row[scene] if scene in row else WEIGHTS[row[scene+"の評価"]]


def job(panel, actor, order, stage, records):
    previous = base.job(panel, actor, order, "solo", {})
    name = f"{order}_{stage}"
    if stage in ("repeat", "defined"):
        source = previous["prompt"]
        if stage == "defined":
            source = source.replace("\n資料 ", MEANING+"\n資料 ", 1)
        return dict(previous, name=name, prompt=source)
    if stage not in STAGES:
        raise ValueError("未知の検査段階です")
    reverse = order == "reverse"
    records_by_issue = json.loads(previous["prompt"].split("\n資料 ")[1].split("\n")[0])
    choices = {}
    guide = base.ACTORS[actor]+"を担当。"+base.RULES+MEANING+DETAILS
    if stage != "separate":
        guide += REVIEW
    for key, entry in records_by_issue.items():
        if stage in ("self", "exchange"):
            entry["前回の自分の判断"] = records["separate"][actor][key]
        if stage == "exchange":
            entry["相手の判断"] = records["separate"][base.other(actor)][key]
        fields = [*entry["資料"], "資料なし"]
        values = choices[key] = {"指摘の引用": fields, "支えの引用": fields}
        for scene in entry["今後の仮定"]:
            values[scene+"の観測"] = list(SIGN.values())
            values[scene+"の評価"] = list(WEIGHTS)
            values[scene+"の確認"] = NEXT
    return ex.job(name, guide, records_by_issue, choices, reverse=reverse)


def study(panel, call):
    rounds = {}
    for order in base.ORDERS:
        series = rounds[order] = {}
        for stage in STAGES:
            step = series[stage] = {}
            for actor in base.ACTORS:
                task = job(panel, actor, order, stage, series)
                answers = step[actor] = ex.parsed(task, call(actor, task))
                failures = [key for key in panel if key not in answers or not check(panel[key], answers[key], stage)]
                if failures:
                    return dict(state="held", rounds=rounds, issues=failures, stopped_at=actor+"_"+task["name"])
    return dict(state="complete", rounds=rounds)


def inspect(args):
    inputs = base.inspect(args)
    root, settings, spec, panel, *_ = inputs
    original, new = base.evaluate(inputs)
    if new or original["state"] != ("complete" if panel else "not_applicable"):
        raise ValueError("先に二つの観測についての相互質問を完了してください")
    if panel:
        for order in base.ORDERS:
            for role in base.ACTORS:
                source = base.job(panel, role, order, "solo", {})
                matches = [r for r in original["logs"] if r["actor"] == role and r["name"] == source["name"]]
                if len(matches) != 1 or matches[0]["request"] != digest(source):
                    raise ValueError("初回と同じ質問を復元できません")
    plan = dict(spec, initial=original["state"], prior=digest(original), instructions=digest(GUIDE))
    return root, settings, plan, panel, original, inputs


def evaluate(bundle, limit=0, runner=None):
    root, settings, spec, panel, prior, *_ = bundle
    if digest(prior) != spec["prior"] or (not panel and limit):
        raise ValueError("元の対話または追加の上限を確認してください")
    day = spec["date"]
    data, count = team_focus_trial.run(root, {day: (spec, panel)}, settings, limit, runner, None, None,
                                       name=NAME, instructions=GUIDE, per_day=LIMIT, experiment=study)
    return data[day], count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    base.options(parser)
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
        for model in base.debate.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, request):
            return chatgpt_research.infer(exe, model, request)

    result, count = evaluate(bundle, args.limit, runner)
    print(spec["date"], result["state"], result.get("stopped_at", ""), "新規", count)
    print("相殺と材料の不足を確かめる検査。優先・当初の登録を変更しません")
    return int(result["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
