"""同じ観測と主張について、対話を読む前後に相当する別々の統括の見方を比較する。"""
from __future__ import annotations

import chatgpt_research
from swing.forward import digest
import team_cross
import team_dialogue
import team_exchange as ex
import team_extension
import team_peer

STANCES = ("支持を維持", "支持を弱める", "判断保留")
QUESTIONS = ("仮説", "重視する懸念", "次の確認")
TESTS = {"facts": (False, False), "facts_reversed": (False, True),
         "debate": (True, False), "debate_reversed": (True, True)}
MODELS = ("original", "peer")


def packet(cases, first, notes, dialogue, *, light):
    # 実測の旧試験でも、ここで行う新しい依頼には訂正した出来高の説明を使う。
    source = {label: dict(row, include_flat=light) for label, row in cases.items()}
    data = team_cross.targets(source, first, notes)
    rounds = dialogue["rounds"]
    material, debate = {}, {}
    for label, row in data.items():
        material[label] = {k: v for k, v in row.items() if k != "専門"}
        debate[label] = {}
        for key in row["論点"]:
            item = f"{label}_{key}"
            debate[label][key] = dict(判定甲=rounds["own"][item], 判定乙=rounds["opponent"][item],
                                      強気の応答=rounds["response"][item],
                                      応答を受けた乙=rounds["after"][item])
    return material, debate


def request(material, debate, name):
    include, reverse = TESTS[name]
    inputs, options = {}, {}
    for label, row in material.items():
        data = inputs[label] = row.copy()
        if include:
            data["追加の議論"] = debate[label]
        concerns = [*row["論点"], ex.SKIP]
        options[label] = dict(仮説=STANCES, 重視する懸念=concerns, 次の確認=[row["強気"], *concerns])
    guide = ("統括による研究上の仮説の再検討。最初の強気の根拠は固定。観測だけで今も数週間の上昇仮説を"
             "支持できれば支持を維持、懸念で弱まるなら支持を弱める、判断するだけの資料がなければ判断保留。"
             "論点ごとに示した質問は将来の確認事項で、観測事実には含めない。最も重い懸念を1つ、"
             "次に調べたいことを1つ選ぶ。次の確認で強気の根拠を選ぶと、その見直し条件を調べる。"
             "有力なものがなければ留保。仮に対話があっても多数決をせず、一致を独立の証拠として加算しない。"
             "異なる指標の改善で他の弱点が解決したと判断しない。注記の寄与は資料不足。")
    return ex.job(name, guide, inputs, options, reverse=reverse)


def changes(values):
    plain, plain_reverse, after, after_reverse = values
    return dict(different=plain != after, reverse_different=plain_reverse != after_reverse,
                varied_before=plain != plain_reverse, varied_after=after != after_reverse,
                stable_difference=(plain == plain_reverse and after == after_reverse and plain != after))


def assess(replies, labels):
    result = {}
    for actor, data in replies.items():
        by_label = result[actor] = {}
        for label in labels:
            fields = by_label[label] = {}
            for key in QUESTIONS:
                values = [data[name][label][key] for name in TESTS]
                fields[key] = dict(values=values, **changes(values))
    return result


def study(material, debate, call):
    if not material:
        return dict(state="not_applicable", rows={})
    replies = {actor: {} for actor in MODELS}
    for name in TESTS:
        job = request(material, debate, name)
        for actor in MODELS:
            answer = ex.parsed(job, call(actor, job))
            if set(answer) != set(material):
                return dict(state="held", stopped_at=f"{actor}/{name}")
            replies[actor][name] = answer
    return dict(state="complete", rows=assess(replies, material), topics=material)


def evaluate(out, plan, cases, first, notes, peer_name, limit=0, runner=None):
    dialogue, _ = team_dialogue.evaluate(out, plan, cases, first, notes, peer_name)
    if dialogue["state"] not in ("complete", "not_applicable"):
        raise ValueError("対話の照合が未完了です")
    material, debate = packet(cases, first, notes, dialogue, light=plan["kind"] == "light_research")
    spec = dict(date=plan["date"], version=1, dialogue=digest(dialogue), material=digest(material),
                models=[plan["model"], peer_name], order=list(TESTS), changes_priority=False)
    return team_extension.paired(out, plan, team_peer.alternate(plan, peer_name), "synthesis", spec,
                                 lambda call: study(material, debate, call), limit, runner)


def counts(by_label):
    return {k: {item: sum(case[k][item] for case in by_label.values())
                for item in ("varied_before", "varied_after", "stable_difference")}
            for k in QUESTIONS}


def main(argv=None):
    args = team_extension.arguments(__doc__, argv)
    plan, cases, first, notes = team_extension.baseline(args.out, args.input)
    runner = team_extension.executor(args, team_peer.alternate(plan, args.model))
    if runner:
        chatgpt_research.arguments(args.codex, "schema", plan["model"])
    result, fresh = evaluate(args.out, plan, cases, first, notes, args.model, args.limit, runner)
    print(result["state"], "新規", fresh)
    if result.get("stopped_at"):
        print("保留", result["stopped_at"])
    for actor, by_label in result.get("rows", {}).items():
        print(actor, "対象", len(by_label), counts(by_label))
    return int(result["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
