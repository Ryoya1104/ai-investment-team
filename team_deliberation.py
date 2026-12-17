"""全論点の質問と、その対話まで統括に見せた場合を同じ評価形式で比較する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_cross
import team_dialogue
import team_exchange as ex
import team_extension
import team_focus_trial as trial
from team_history import MODELS
import team_inputs
import team_monthly_filing_trial as filing
from team_peer import prior_turns
import team_version_trial as revised

TIMING = ("候補日までに強かったことと、翌朝から数週間の上昇を支持することを分ける。"
          "高値更新や上向きが今も続くかはまだ不明。似た日足の動きや同じ決算を独立の票にしない。"
          "業績の比較に必要な注記は値動きから結論を出さない。"
          "見直す条件や追加の質問は未観測。発言は同じ資料への解釈で新しい観測ではない。"
          "別の指標の改善や応答者の同意だけで元の指摘が解決したことにはならない。")
ARMS = ("repeat", "timing", "questions", "dialogue", "questions_again", "dialogue_again",
        "questions_reverse", "dialogue_reverse")
CONTROL = ("questions", "questions_again", "questions_reverse")
TREATMENT = ("dialogue", "dialogue_again", "dialogue_reverse")
GUIDE = dict(timing=TIMING, arms=list(ARMS), roles=["own", "opponent", "response", "after"])
NAME = "deliberation"


def original(cases, first, logs):
    initial = first["comparison"]
    if not initial["complete"] or set(initial["rows"]) != set(cases):
        raise ValueError("当初の統括を復元できません")
    team = prior_turns(first)
    for label, row in initial["rows"].items():
        for field in ("弱気", "再応答", "リスク"):
            if row[field] is not None:
                team[label][field] = row[field]
    answers = {k: r["統括"] for k, r in initial["rows"].items()}
    prior = dict(rows=answers, priority=initial["lead"])

    def check(job):
        matches = [x for x in logs if x["name"] == "lead" and x.get("actor", "original") == "original"]
        if len(matches) != 1 or matches[0]["request"] != digest(job):
            raise ValueError("当初の質問を再現できません")
        return json.dumps(dict(answers, 優先=prior["priority"]))

    if ex.appraisal(cases, check, team) != prior or prior["priority"] is None:
        raise ValueError("当初の統括と差があります")
    return team, prior


def prepare(cases, first, notes, discussion):
    logs = first["logs"] + first.get("reused", [])
    team, prior = original(cases, first, logs)
    records = team_cross.targets(cases, first, notes)
    if discussion is not None:
        if discussion["state"] != ("complete" if records else "not_applicable"):
            raise ValueError("全論点の対話の記録に差があります")
        validate(records, discussion["rounds"])
    return dict(cases=cases, team=team, initial=prior, topics=records,
                rounds=None if discussion is None else discussion["rounds"])


def validate(topics, rounds):
    items = set(team_dialogue.topics(topics))
    expected = set(GUIDE["roles"]) | {"control"} if items else set()
    if set(rounds) != expected or any(set(rows) != items for rows in rounds.values()):
        raise ValueError("追加の議論に不足または別の論点があります")


def materials(base, topics, rounds, arm):
    if arm in ("repeat", "timing"):
        return base
    data = {k: r.copy() for k, r in base.items()}
    for label, row in topics.items():
        extra = data[label]
        extra["追加の質問"] = row["論点"]
        if arm in TREATMENT:
            answers = extra["追加の議論"] = {}
            for key in row["論点"]:
                item = label+"_"+key
                answers[key] = dict(判定甲=rounds["own"][item], 判定乙=rounds["opponent"][item],
                                    強気の応答=rounds["response"][item], 応答を受けた乙=rounds["after"][item])
    return data


def contrast(values):
    if "questions" not in values:
        return dict(repeat=values["original"] != values["repeat"],
                    timing=values["repeat"] != values["timing"], indexed=None,
                    paired=None, repeated=None, order=None, stable_change=None)
    a, b = [[values[k] for k in keys] for keys in (CONTROL, TREATMENT)]
    paired = [x != y for x, y in zip(a, b)]
    repeated = a[0] != a[1] or b[0] != b[1]
    order = a[0] != a[2] or b[0] != b[2]
    return dict(repeat=values["original"] != values["repeat"],
                timing=values["repeat"] != values["timing"], indexed=values["timing"] != a[0],
                paired=paired, repeated=repeated, order=order,
                stable_change=not repeated and not order and paired[0])


def outcome(topics, turns):
    rows = {}
    for label in turns["original"]["rows"]:
        batch = {arm: r["rows"][label] for arm, r in turns.items()}
        checks = {field: contrast({a: row[field] for a, row in batch.items()}) for field in ("評価", "根拠")}
        rows[label] = dict(issues=list(topics.get(label, {}).get("論点", {})), **checks)
    return dict(state="complete", turns=turns, rows=rows,
                priority=contrast({a: v["priority"] for a, v in turns.items()}))


def study(data, call):
    topics, rounds = data["topics"], data["rounds"]
    if rounds is None:
        discussion = team_dialogue.discuss(data["cases"], topics, call)
        if discussion["state"] == "held":
            return dict(state="held", stopped_at=discussion["stopped_at"])
        rounds = discussion["rounds"]
    validate(topics, rounds)
    turns = dict(original=data["initial"])
    for arm in ARMS:
        if not topics and arm not in ("repeat", "timing"):
            break
        rows = materials(data["team"], topics, rounds, arm)

        def ask(job):
            return call("original", dict(job, name=arm))

        result = ex.appraisal(data["cases"], ask, rows, reverse=arm.endswith("_reverse"),
                              guidance="" if arm == "repeat" else TIMING)
        if result["priority"] is None or set(result["rows"]) != set(data["cases"]):
            return dict(state="held", stopped_at=arm)
        turns[arm] = result
    return dict(outcome(topics, turns), rounds=rounds, topics=topics, compared=bool(topics))


def sample(day, group, first, data, mode):
    spec = dict(date=day, version=1, mode=mode, source=digest(group), initial=first["state"],
                report=digest(first), subjects=digest(data), models=list(MODELS),
                instructions=digest(GUIDE), orders=False, changes_priority=False)
    return spec, data


def live_records(args, folder):
    path = args.revised or args.input
    snapshot = team_inputs.load(path)
    if snapshot["version"] != 4:
        raise ValueError("決算注記と出来高の説明を補正した第4版を使ってください")
    day = snapshot["date"]
    if args.revised:
        plan, before, info, cases = revised.prepare(folder, args.input, args.revised)
        first, _ = revised.study(folder, plan, before, info, cases)
        notes = snapshot["report"].get("filing_notes", {})
        discussion = None
        if info["source_sha256"] != digest(snapshot):
            raise ValueError("入力に差があります")
    else:
        plan, cases, first, notes = team_extension.baseline(folder, args.input)
        if plan["source_sha256"] != digest(snapshot):
            raise ValueError("固定した入力に差があります")
        discussion, _ = team_dialogue.evaluate(folder, plan, cases, first, notes, MODELS[1])
    if first["state"] != "complete" or plan["model"] != MODELS[0]:
        raise ValueError("当初のモデル・実行記録を照合できません")
    return snapshot, plan, first, discussion, prepare(cases, first, notes, discussion)


def live(args, folder):
    snapshot, plan, first, discussion, data = live_records(args, folder)
    day = snapshot["date"]
    source = dict(date=day, packets={day: snapshot["report"]}, overlap=[])
    return {day: sample(day, snapshot, first, data, "live")}, plan["settings"], source


def archive(ref, *, observe=None):
    packets = {}
    results = ref.verified()
    if observe:
        observe(results)
    for d, group in ref.enriched["packets"].items():
        report = results[d]
        if report["state"] == "complete":
            first = dict(report, comparison=report["initial"])
            cases = filing.cases_for(group)
            data = prepare(cases, first, group["notes"], report["dialogue"])
            if data["initial"]["priority"] != ex.SKIP:
                raise ValueError("過去の資料に優先があります")
        elif report["state"] in ("held", "no_candidates"):
            data = {}
        else:
            raise ValueError("月初の記録が未確定です")
        packets[d] = sample(d, group, report, data, "filing")
    return packets, ref.settings, ref.enriched


def inputs(args):
    root = team_inputs.private_folder(args.folder)
    if args.input:
        packets, settings, source = live(args, root)
    else:
        if not args.archive or args.revised:
            raise ValueError("月初には決算履歴を指定し、実測資料と混ぜないでください")
        ref, _ = filing.load(args)
        packets, settings, source = archive(ref)
        root /= "publications"
    return root / "reconsider" / source["date"], packets, settings, source


def needed(data):
    if not data:
        return 0
    if not data["topics"]:
        return 2
    return len(ARMS)+(5 if data["rounds"] is None else 0)


def conduct(root, packets, settings, limit=0, runner=None, through=None, progress=None):
    if limit > sum(needed(v) for _, v in packets.values()):
        raise ValueError("追加の依頼数が計画を超えています")
    return trial.run(root, packets, settings, limit, runner, through, progress, name=NAME,
                     instructions=GUIDE, per_day=len(ARMS)+5, experiment=study)


def summary(results):
    stats = Counter()
    for item in results.values():
        if item["state"] != "complete":
            stats["未比較日"] += 1
            continue
        for rec in item["rows"].values():
            stats["対象"] += 1
            stats["論点数"] += len(rec["issues"])
            if rec["issues"]:
                stats["対話あり"] += 1
                for k in ("repeat", "timing", "indexed", "repeated", "order", "stable_change"):
                    stats[k] += rec["評価"][k]
                stats["通常順の差"] += rec["評価"]["paired"][0]
    return dict(stats)


def options(parser):
    trial.options(parser)
    parser.add_argument("--revised", type=Path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    options(parser)
    parser.add_argument("--limit", required=True, type=int)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--codex", type=Path)
    args = parser.parse_args(argv)
    trial.check(args, parser)
    if args.inspect and (args.limit or args.through) or args.limit and not args.codex:
        parser.error("確認は上限0、新規の依頼には公式CLIを指定してください")
    root, packets, settings, source = inputs(args)
    if args.inspect:
        print("当初の統括と照合", len(packets), "日",
              sum(len(v.get("cases", {})) for _, v in packets.values()), "社、初回の上限",
              sum(needed(v) for _, v in packets.values()))
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元のCLIの設定と一致しません")
        for name in MODELS:
            chatgpt_research.arguments(exe, "schema", name)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def show(day, item, n):
        print(day, item["state"], item.get("stopped_at", ""), "新規", n, flush=True)

    end = args.through.isoformat() if args.through else None
    results, n = conduct(root, packets, settings, args.limit, runner, end, show)
    print("今回の新規", n)
    if (end or max(packets)) not in results or any(v["state"] == "held" for v in results.values()):
        return 1
    print(summary(results))
    print("当初の優先・登録への反映なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
