"""初回回答の表示と強気の応答の表示を分けて、弱気役の見方を対照する。"""
from __future__ import annotations

from collections import Counter

from swing.forward import digest
import team_cross
import team_dialogue as dialog
import team_exchange as ex
import team_extension
import team_peer

# (自分の初回を表示, 強気側の応答を表示)
CONDITIONS = dict(neither=(False, False), prior=(True, False), reply=(False, True), both=(True, True))
PAIRS = dict(add_prior=("neither", "prior"), add_prior_with_reply=("reply", "both"),
             add_reply=("neither", "reply"), add_reply_with_prior=("prior", "both"))
CATEGORIES = ("unchanged", "to_initial", "from_initial", "other_change", "varied")
QUESTIONS = ("影響", "関連")
ORDER = [(k, False) for k in CONDITIONS] + [(k, True) for k in reversed(CONDITIONS)]


def request(records, debate, condition, reverse):
    show_prior, show_reply = CONDITIONS[condition]
    data = {"対象": records}
    if show_prior:
        data["自分の初回判定"] = debate["opponent"]
    if show_reply:
        data["強気側からの応答"] = debate["response"]
    options = {}
    for name, (_, key) in dialog.topics(records).items():
        options[name] = {"関連": dialog.RELATED, "影響": dialog.EFFECT}
        if key == "F5":
            options[name]["業績への寄与"] = dialog.ATTRIBUTION
    guide = ("弱気側の検討。各社について強気の根拠と論点の関連、上昇仮説への影響を個別に判断。"
             "中核は主張の成立条件、補助は補強の有無、別の論点は主張と切り分けて確認すべきこと。"
             "影響は当該仮説に対する評価。判断した人や繰り返しの数で重みを変えず、観測事実で判断。"
             "F5はその変更が営業利益の増減にどう寄与したかを資料に即して判定。"
             "不明な場合は中立やゼロと区別する。")
    return ex.job(condition + ("_reverse" if reverse else ""), guide, data, options, reverse=reverse)


def classify(initial, left, right):
    if left[0] != left[1] or right[0] != right[1]:
        return "varied"
    if left[0] == right[0]:
        return "unchanged"
    if right[0] == initial:
        return "to_initial"
    if left[0] == initial:
        return "from_initial"
    return "other_change"


def analyze(original, answers):
    rows = {}
    for topic, before in original.items():
        rows[topic] = {}
        for key in QUESTIONS:
            initial = before[key]
            values = {k: [answers[k + suffix][topic][key] for suffix in ("", "_reverse")]
                      for k in CONDITIONS}
            effects = {k: classify(initial, values[left], values[right]) for k, (left, right) in PAIRS.items()}
            rows[topic][key] = dict(initial=initial, answers=values, effects=effects)
    return rows


def totals(rows):
    result = {}
    for key in QUESTIONS:
        result[key] = {}
        for label in PAIRS:
            counted = Counter(row[key]["effects"][label] for row in rows.values())
            result[key][label] = {k: counted[k] for k in CATEGORIES}
    return result


def study(records, dialogue, call):
    if not records:
        if dialogue["state"] != "not_applicable":
            raise ValueError("初回の対話の対象と一致しません")
        return dict(state="not_applicable", rows={})
    rounds = dialogue["rounds"]
    labels = set(dialog.topics(records))
    if (dialogue["state"] != "complete" or not labels
            or any(set(rounds[k]) != labels for k in ("opponent", "response"))):
        raise ValueError("初回回答または応答がそろっていません")
    answers = {}
    for condition, reverse in ORDER:
        job = request(records, rounds, condition, reverse)
        response = ex.parsed(job, call(job))
        bad = dialog.unsupported(response)
        if set(response) != labels or bad:
            return dict(state="held", stopped_at=job["name"], unsupported=bad)
        answers[job["name"]] = response
    return dict(state="complete", rows=analyze(rounds["opponent"], answers))


def conduct(out, alternate, first, records, dialogue, limit=0, runner=None):
    spec = dict(version=1, targets=digest(records), dialogue=digest(dialogue), changes_priority=False,
                order=[list(pair) for pair in ORDER])
    return team_extension.conduct(out, alternate, first, "prior", spec,
                                  lambda call: study(records, dialogue, call), limit, runner)


def evaluate(out, plan, cases, first, notes, peer_name, limit=0, runner=None):
    previous, _ = dialog.evaluate(out, plan, cases, first, notes, peer_name)
    if previous["state"] not in ("complete", "not_applicable"):
        raise ValueError("元の対話を確認できません")
    # 実測旧版の文面と追加試験の文面を混ぜない。条件内ではT5の説明を統一する。
    if plan["kind"] == "light_research":
        cases = {k: dict(c, include_flat=True) for k, c in cases.items()}
    records = team_cross.targets(cases, first, notes)
    return conduct(out, team_peer.alternate(plan, peer_name), first, records, previous, limit, runner)


def main(argv=None):
    args = team_extension.arguments(__doc__, argv)
    plan, cases, first, notes = team_extension.baseline(args.out, args.input)
    runner = team_extension.executor(args, team_peer.alternate(plan, args.model))
    result, fresh = evaluate(args.out, plan, cases, first, notes, args.model, args.limit, runner)
    print(result["state"], "新規", fresh, "論点", len(result.get("rows", {})))
    if result.get("rows"):
        print("仮説への影響", totals(result["rows"])["影響"])
    if result.get("stopped_at"):
        print("保留", result["stopped_at"])
    return int(result["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
