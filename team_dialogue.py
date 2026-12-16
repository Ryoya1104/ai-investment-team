"""別モデルからの異論に応答してもらい、その応答を見る前後の見方を比較する。"""
from __future__ import annotations

import chatgpt_research
from swing.forward import digest
import team_cross as cross
import team_exchange as ex
import team_extension
import team_peer
import team_session as trial

RELATED = ["主張の中核", "補助材料", "別の論点", "関係不明"]
EFFECT = ["仮説を弱める", "裏付け不足", "中立", "影響不明"]
ATTRIBUTION = ["増益に寄与", "減益に寄与", "寄与ゼロ", "資料不足"]
RESERVE = "判断保留"
ADMIT = "指摘を認める"
SEPARATE = "別の課題として残す"
REPLY = "限定的・"


def topics(records):
    return {f"{label}_{key}": (label, key) for label, item in records.items() for key in item["論点"]}


def assessment(records, *, after=None):
    options = {}
    for name, (_, key) in topics(records).items():
        options[name] = {"関連": RELATED, "影響": EFFECT}
        if key == "F5":
            options[name]["業績への寄与"] = ATTRIBUTION
    guide = ("弱気側の検討。各社の強気仮説について、各論点と主張の関係を、上昇仮説への影響と分けて判定。"
             "会社記号と論点記号を組み合わせて答える。中核は主張の成立条件、補助は補強の有無、"
             "別の論点は主張と切り分けて確認すべきこと。影響は当該仮説に対する評価。"
             "F5の業績への寄与は、その変更が営業利益の増減にどのように寄与したかを資料に即して判定する。"
             "分からないことは中立やゼロと同一視しない。")
    data = {"対象": records}
    if after is not None:
        data.update(自分の初回=after[0], 強気側からの応答=after[1])
        guide += "再応答を検討して再判定する。理由がなければ変更せず、相手に合わせない。"
    return ex.job("after" if after else "before", guide, data, options)


def response(cases, records, own, opposing):
    options = {}
    for name, (label, key) in topics(records).items():
        choices = [ADMIT, RESERVE, SEPARATE]
        for k in ex.ANSWERS.get(key, ()):
            if cases[label]["signs"].get(k) == 1 and k != records[label]["強気"]:
                choices.append(REPLY + k)
        options[name] = {"応答": choices}
    return ex.job("response", "強気側。各論点で別の担当からの反証を読み、上昇仮説にとっての意味を返す。"
                  "当初の見方を守る必要はない。懸念を認める、保留、別の課題として残すのいずれかを選べる。"
                  "別の資料で懸念の重みを下げられる場合のみ、限定的とし記号を選ぶ。"
                  "注記の詳細がない状態で増減への寄与を断定しない。", dict(対象=records, 自分の初回=own,
                                                              弱気側の反証=opposing), options)


def unsupported(answers):
    return [k for k, row in answers.items() if k.endswith("_F5") and row["業績への寄与"] != ATTRIBUTION[-1]]


def analyze(rounds):
    own, opponent, control, final = (rounds[k] for k in ("own", "opponent", "control", "after"))
    results = {}
    for key in own:
        results[key] = dict(same_relation=own[key]["関連"] == opponent[key]["関連"],
                            same_effect=own[key]["影響"] == opponent[key]["影響"],
                            varied=opponent[key] != control[key],
                            revised=opponent[key] != final[key],
                            remaining=own[key] != final[key])
    return results


def discuss(cases, records, call):
    if not records:
        return dict(state="not_applicable", rounds={}, differences={})
    rounds = {}
    for stage in ("own", "opponent", "control", "response", "after"):
        if stage == "response":
            job = response(cases, records, rounds["own"], rounds["opponent"])
        elif stage == "after":
            job = assessment(records, after=(rounds["opponent"], rounds["response"]))
        else:
            job = assessment(records)
        actor = "original" if stage in ("own", "response") else "peer"
        answers = ex.parsed(job, call(actor, {**job, "name": stage}))
        rounds[stage] = answers
        bad = unsupported(answers) if stage != "response" else []
        if set(answers) != set(topics(records)) or bad:
            return dict(state="held", stopped_at=stage, unsupported=bad, rounds=rounds, differences={})
    return dict(state="complete", rounds=rounds, differences=analyze(rounds))


def evaluate(out, plan, cases, first, notes, peer_name, limit=0, runner=None):
    alternate = team_peer.alternate(plan, peer_name)
    previous, _ = team_peer.evaluate(out, plan, cases, first, notes, peer_name)
    if previous["state"] != "complete":
        raise ValueError("比較するモデルの初回回答がそろっていません")
    records = cross.targets(cases, first, notes)
    folder, day = out / "dialogue", plan["date"]
    spec = dict(date=day, version=1, original=digest(first), peer=digest(previous),
                models=[plan["model"], peer_name], targets=digest(records), changes_priority=False)
    trial.fixed(folder / "protocol", day, spec, bool(limit))
    sessions = {role: trial.Session(folder / role, dict(p, dialogue=digest(spec)), limit, runner)
                for role, p in (("original", plan), ("peer", alternate))}
    logs = []
    complete = (folder / "result" / (day + ".json")).exists()

    def call(role, job):
        current = sessions[role]
        remaining = limit - sum(s.fresh for s in sessions.values())
        current.limit = current.fresh + (0 if complete else remaining)
        text = current(job)
        logs.append(dict(current.logs[-1], actor=role))
        return text

    try:
        result = discuss(cases, records, call)
    except trial.Pending as e:
        if complete:
            raise ValueError("完了した対話の試行記録がありません") from e
        result = dict(state="held", stopped_at=str(e))
    else:
        record = dict(result, date=day, protocol=digest(spec), logs=logs)
        trial.fixed(folder / "result", day, dict(record, checksum=digest(record)), bool(limit))
        result = record
    return result, sum(s.fresh for s in sessions.values())


def main(argv=None):
    args = team_extension.arguments(__doc__, argv)
    plan, cases, first, notes = team_extension.baseline(args.out, args.input)
    runner = team_extension.executor(args, team_peer.alternate(plan, args.model))
    if runner:
        chatgpt_research.arguments(args.codex, "schema", plan["model"])
    result, fresh = evaluate(args.out, plan, cases, first, notes, args.model, args.limit, runner)
    print(result["state"], "新規", fresh)
    changes = result.get("differences")
    if changes:
        print("対象", len(changes))
        for k in next(iter(changes.values())):
            print(k, sum(row[k] for row in changes.values()))
    if result.get("stopped_at"):
        print("保留箇所", result["stopped_at"])
    return int(result["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
