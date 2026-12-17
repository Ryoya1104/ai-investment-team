"""強気の重複とその再判定だけを一社ずつ置き換え、統括が何を変えるか確認する。"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_deliberation as debate
import team_deliberation_cross as cross
import team_exchange as ex
import team_support_trial as study

NAME = "support-lead"
ARMS = debate.TREATMENT
GUIDE = dict(arms=list(ARMS), timing=debate.TIMING, edits=study.EDITS, one_company=True,
             orders=False, changes_priority=False)


def options(data, result):
    """一つの会社の該当箇所をまとめる。弱気の解釈まで同じなら同じ入力。"""
    groups = {}
    for key in data["duplicates"]:
        label, issue = data["eligible"][key]
        if key != label+"_"+issue or data["rounds"]["response"][key]["応答"] != study.DUPLICATE:
            raise ValueError("当初の重複と異なります")
        groups.setdefault(label, []).append(key)
    variants = {}
    for label, keys in groups.items():
        choices = variants[label] = {}
        for review, stage in study.EDITS.items():
            updated = {key: dict(response=result["strong"][stage][key], after=result["reviews"][review][key])
                       for key in keys}
            if any(v["response"]["応答"] == study.DUPLICATE for v in updated.values()):
                raise ValueError("変更後も同じ重複があります")
            if updated not in choices.values():
                choices[stage] = updated
    return variants


def revised(data, label, stage):
    edits = data["variants"][label][stage]
    base = data["rounds"]
    if not edits or any(not k.startswith(label+"_") or base["response"][k]["応答"] != study.DUPLICATE
                        for k in edits):
        raise ValueError("別の会社または別の応答が含まれています")
    updates = {}
    for field in ("response", "after"):
        updates[field] = dict(base[field])
        for k, row in edits.items():
            original = base[field][k]
            if row[field].keys() != original.keys():
                raise ValueError("回答の形式が異なります")
            # 文字列として統括が読むため、回答内の項目の並びも当初の順にそろえる。
            updates[field][k] = {item: row[field][item] for item in original}
    return dict(base, **updates)


def group_for(original, prior, data, result):
    if not data or not data["duplicates"] or result["state"] == "partial":
        return {}
    if (result["state"] != "complete" or prior["state"] != "complete" or data["rounds"] != prior["rounds"]
            or original["topics"] != data["topics"] or original["cases"] != data["cases"]):
        raise ValueError("比較元の議論を確認できません")
    for key in ARMS:
        cross.verify_question(original, prior, key)
    return dict(cases=data["cases"], team=original["team"], topics=data["topics"], rounds=data["rounds"],
                baseline={k: prior["turns"][k] for k in ARMS}, variants=options(data, result))


def inputs(args):
    source = {}

    def remember(packets, reports):
        source.update({d: (inputs, reports[d]) for d, (_, inputs) in packets.items()})

    bundle = study.prepare(args, observe=remember)
    root, settings, entries, prior = bundle
    checked, _ = study.replay(bundle)
    study.summarize(entries, checked)
    samples, excluded = {}, {}
    for day, (old, data) in entries.items():
        record = checked[day]
        original, previous = source[day]
        if (old["date"] != day or old["baseline"] != digest(previous) or old["origin"] != digest(prior)
                or data and (record["date"] != day or record["protocol"] != digest(old))):
            raise ValueError("元の試行と日付・資料が異なります")
        if record["state"] == "partial":
            excluded[day] = list(data["duplicates"])
        group = group_for(original, previous, data, record)
        plan = dict(date=day, version=1, source=old["source"], mode=prior["mode"], original=digest(previous),
                    checked=digest(record), initial=record["state"], subjects=digest(group),
                    instructions=digest(GUIDE), models=list(debate.MODELS), orders=False, changes_priority=False)
        samples[day] = plan, group
    return bundle, (root, settings, samples, prior, excluded)


def prepare(args):
    return inputs(args)[1]


def examine(data, call):
    changes = {}
    for label, variants in data["variants"].items():
        changes[label] = {}
        for stage in variants:
            turns = changes[label][stage] = {}
            rounds = revised(data, label, stage)
            debate.validate(data["topics"], rounds)
            for arm in ARMS:
                name = label+"_"+stage+"_"+arm
                proof = debate.materials(data["team"], data["topics"], rounds, arm)

                def ask(job):
                    return call("original", dict(job, name=name))
                reply = ex.appraisal(data["cases"], ask, proof, reverse=arm.endswith("_reverse"),
                                     guidance=debate.TIMING)
                if reply["priority"] is None or set(reply["rows"]) != set(data["cases"]):
                    return dict(state="held", stopped_at=name)
                turns[arm] = reply
    return dict(state="complete", changes=changes)


def required(samples):
    return len(ARMS)*sum(len(options) for _, data in samples.values() if data for options in data["variants"].values())


def conduct(bundle, limit=0, runner=None, progress=None):
    root, settings, samples, _, _ = bundle
    maximum = required(samples)
    if limit > maximum:
        raise ValueError("今回の訂正の上限を超えています")
    return study.trial.run(root, samples, settings, limit, runner, None, progress, name=NAME,
                           instructions=GUIDE, per_day=maximum, experiment=examine)


def compare(baseline, changes, select):
    original = [select(baseline[k]) for k in ARMS]
    revised_groups = [[select(turns[k]) for k in ARMS] for turns in changes.values()]
    if not revised_groups:
        raise ValueError("変更後の評価がありません")
    if len(set(original)) != 1:
        return "before_varies"
    if any(len(set(group)) != 1 for group in revised_groups):
        return "after_varies"
    if len({group[0] for group in revised_groups}) > 1:
        return "edits_differ"
    return "same" if revised_groups[0][0] == original[0] else "changed"


def fields(data, changes):
    before = data["baseline"]
    rows = {}
    for label in data["cases"]:
        rows[label] = {field: compare(before, changes, lambda r: r["rows"][label][field])
                       for field in ("評価", "根拠")}
    return rows, compare(before, changes, lambda r: r["priority"])


def summarize(samples, results):
    if set(results) != set(samples):
        raise ValueError("対象日が不足しています")
    counts = Counter()
    for d, (plan, group) in samples.items():
        record = results[d]
        if not group and record["state"] == "not_applicable":
            continue
        if (not group or record["state"] != "complete" or record["date"] != d
                or record["protocol"] != digest(plan) or set(record["changes"]) != set(group["variants"])
                or len(record["logs"]) != required({d: samples[d]})):
            raise ValueError("変更前後の統括がそろっていません")
        for lab, changed in record["changes"].items():
            if set(changed) != set(group["variants"][lab]) or any(set(v) != set(ARMS) for v in changed.values()):
                raise ValueError("変更した条件に不足があります")
            rows, priority = fields(group, changed)
            counts["companies"] += 1
            counts["priority_"+priority] += 1
            for target, cell in rows.items():
                kind = "target" if lab == target else "other"
                for key, outcome in cell.items():
                    counts[kind+"_"+key+"_"+outcome] += 1
    return dict(counts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    study.audit.options(parser)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--codex", type=Path)
    args = parser.parse_args(argv)
    study.audit.check(parser, args)
    if args.limit < 0 or args.limit and (args.inspect or not args.codex):
        parser.error("確認は新規0件。追加の依頼時は公式CLIと上限を指定してください")
    bundle = prepare(args)
    _, settings, samples, prior, excluded = bundle
    print(prior["mode"], "比較する会社", sum(len(d["variants"]) for _, d in samples.values() if d),
          "弱気を確認できない論点", sum(map(len, excluded.values())), "全期間の上限", required(samples), flush=True)
    if args.inspect:
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元の実行条件と異なります")
        chatgpt_research.arguments(exe, "schema", debate.MODELS[0])

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def progress(day, result, count):
        if result["state"] != "not_applicable":
            print(day, result["state"], result.get("stopped_at", ""), "新規", count, flush=True)
    results, new = conduct(bundle, args.limit, runner, progress)
    print("新規", new)
    if set(samples) != set(results) or any(v["state"] == "held" for v in results.values()):
        return 1
    print(summarize(samples, results))
    print("当初の登録を維持。発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
