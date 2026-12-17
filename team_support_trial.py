"""初回の主張から分かる根拠を、再度の支えに使う影響を切り分ける。"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_dialogue as talk
import team_exchange as ex
import team_focus_trial as trial
import team_session
import team_support_check as audit

NAME = "support-trial"
NOTE = (audit.NOTE + "当初の主張がB1の場合、T1を理由に指摘の影響が限定的とはしない。"
        "別の根拠が懸念に答えなければ、指摘を認める、保留、別の課題とすることができる。")
DUPLICATE = talk.REPLY+"T1"
STAGES = ("response", "guided", "filtered", "reverse")
REVIEW = ("after", "revised", "reversed")
EDITS = dict(revised="filtered", reversed="reverse")
GUIDE = dict(note=NOTE, stages=list(STAGES), reviews=list(REVIEW), edits=EDITS,
             measure="all_eligible", originals_only=True, preserve_priority=True)
LIMIT = len(STAGES)+len(REVIEW)


def strong(data, stage):
    rounds = data["rounds"]
    omitted = {k: "T1" for k in data["eligible"]} if stage in EDITS.values() else None
    base = talk.response(data["cases"], data["topics"], rounds["own"], rounds["opponent"],
                         guidance=NOTE if stage != "response" else "", omit=omitted, reverse=stage == "reverse")
    return dict(base, name=stage)


def weak(data, stage, answers):
    rounds = data["rounds"]
    amended = dict(rounds["response"])
    if stage in EDITS:
        for k in data["duplicates"]:
            replacement = answers[EDITS[stage]][k]
            if replacement["応答"] == DUPLICATE:
                raise ValueError("修正先に同じ観測が残っています")
            amended[k] = replacement
    return dict(talk.assessment(data["topics"], after=(rounds["opponent"], amended)), name=stage)


def verify(logs, job, actor, prior):
    matches = [x for x in logs if x["name"] == job["name"] and x["actor"] == actor]
    if (len(matches) != 1 or matches[0]["status"] != "completed" or matches[0]["request"] != digest(job)
            or ex.parsed(job, json.dumps(prior)) != prior or set(job["schema"]["properties"]) != set(prior)):
        raise ValueError("当初の依頼内容または回答を復元できません")


def subject(material, record, stored, logs):
    if not material or not material["topics"]:
        return {}
    topics, cases = material["topics"], material["cases"]
    if topics != record["topics"] or material["rounds"] is not None and material["rounds"] != record["rounds"]:
        raise ValueError("当初の議論と異なります")
    rounds = record["rounds"]
    audit.debate.validate(topics, rounds)
    eligible = {}
    for name, (label, key) in talk.topics(topics).items():
        if (topics[label]["強気"] == "B1" and "T1" in ex.ANSWERS.get(key, ())
                and cases[label]["signs"].get("T1") == 1):
            if (not stored["companies"][label]["high"] or cases[label]["signs"].get(key) != -1
                    or cases[label]["signs"].get("B1") != 1):
                raise ValueError("当時の高値・弱点と選択肢を確認できません")
            eligible[name] = [label, key]
    dup = [k for k in eligible if rounds["response"][k]["応答"] == DUPLICATE]
    expected = [x["label"]+"_"+x["left"] for x in stored["items"]
                if x["stage"] == "dialogue" and x["kind"] == "implied"]
    if sorted(dup) != sorted(expected):
        raise ValueError("重複の照合結果と一致しません")
    if not eligible:
        return {}
    data = dict(cases=cases, topics=topics, rounds=rounds, eligible=eligible, duplicates=dup)
    original = strong(data, "response")
    verify(logs, original, "original", rounds["response"])
    verify(logs, weak(data, "after", {}), "peer", rounds["after"])
    for k in eligible:
        if DUPLICATE not in original["schema"]["properties"][k]["properties"]["応答"]["enum"]:
            raise ValueError("比較対象の回答を選べません")
    return data


def prepare(args, *, observe=None):
    logs = {}

    def remember(records):
        for day, report in records.items():
            logs[day] = report.get("logs", [])+report.get("reused", [])

    root, settings, packets, reports, prior = audit.inspect(args, observe=remember)
    team_session.fixed(root/"support-check", prior["date"], prior, False)
    if observe is not None:
        observe(packets, reports)
    samples = {}
    for day, (base, material) in packets.items():
        result = reports[day]
        data = subject(material, result, prior["daily"][day], logs[day])
        plan = dict(date=day, mode=prior["mode"], baseline=digest(result), source=base["source"],
                    origin=digest(prior), initial=result["state"], subjects=digest(data),
                    models=list(audit.debate.MODELS), instructions=digest(GUIDE), orders=False, changes_priority=False)
        samples[day] = plan, data
    return root, settings, samples, prior


def study(data, call, *, capture=None):
    attempts, reviews = {}, {}
    required = set(talk.topics(data["topics"]))
    for stage in STAGES:
        request = strong(data, stage)
        output = ex.parsed(request, call("original", request))
        if set(output) != required:
            return dict(state="held", stopped_at=stage)
        attempts[stage] = output
    if capture is not None:
        capture.update(attempts)
    if data["duplicates"]:
        for stage in REVIEW:
            request = weak(data, stage, attempts)
            output = ex.parsed(request, call("peer", request))
            if set(output) != required or talk.unsupported(output):
                return dict(state="held", stopped_at=stage)
            reviews[stage] = output
    return dict(state="complete", rows=rows_for(data, attempts, reviews), strong=attempts, reviews=reviews)


def rows_for(data, attempts, reviews):
    rows = {}
    for key in data["eligible"]:
        initial = data["rounds"]["response"][key]["応答"]
        fields = dict(initial=initial, **{k: v[key]["応答"] for k, v in attempts.items()})
        peer = {}
        if reviews and key in data["duplicates"]:
            peer = dict(initial=data["rounds"]["after"][key], **{k: v[key] for k, v in reviews.items()})
        rows[key] = dict(choices=fields, peer=peer)
    return rows


def required(samples):
    return sum(len(STAGES)+(len(REVIEW) if entry["duplicates"] else 0)
               for _, entry in samples.values() if entry)


def conduct(bundle, limit=0, runner=None, progress=None, *, capture=None):
    root, settings, samples, _ = bundle
    if limit > required(samples):
        raise ValueError("上限が今回の対象に必要な件数を超えます")
    if capture is not None and (limit or len(samples) != 1):
        raise ValueError("片側の照合は日別・新規0件のときだけ行います")
    return trial.run(root, samples, settings, limit, runner, None, progress, name=NAME, instructions=GUIDE,
                     per_day=LIMIT, experiment=lambda data, call: study(data, call, capture=capture))


def replay(bundle, progress=None):
    """一日の弱気の応答未確認で、他の日や確認済みの強気回答を捨てない。"""
    root, settings, samples, prior = bundle
    results = {}
    for day, (plan, data) in sorted(samples.items()):
        attempts = {}
        single = root, settings, {day: (plan, data)}, prior
        individual, fresh = conduct(single, capture=attempts)
        if fresh:
            raise ValueError("再生では新規の依頼はできません")
        result = individual[day]
        if (result["state"] == "held" and result.get("stop_reason") == "unavailable"
                and result["stopped_at"] in REVIEW and set(attempts) == set(STAGES) and data["duplicates"]):
            result = dict(result, state="partial", date=day, protocol=digest(plan),
                          rows=rows_for(data, attempts, {}), strong=attempts, reviews={})
        results[day] = result
        if progress:
            progress(day, result, 0)
    return results, 0


def effect(peer):
    values = {k: x["影響"] for k, x in peer.items()}
    if values["initial"] != values["after"]:
        return "repeat_changed"
    if values["revised"] != values["reversed"]:
        return "correction_varied"
    return "same" if values["initial"] == values["revised"] else "changed"


def summarize(samples, results):
    if set(samples) != set(results):
        raise ValueError("未実施の対象があります")
    counts = Counter()
    for d, (_, data) in samples.items():
        result = results[d]
        if not data and result["state"] == "not_applicable":
            continue
        partial = result["state"] == "partial"
        if (not data or result["state"] not in ("complete", "partial")
                or set(result["rows"]) != set(data["eligible"])):
            raise ValueError("回答がそろっていません")
        if partial:
            if (not data["duplicates"] or result.get("stop_reason") != "unavailable"
                    or result.get("stopped_at") not in REVIEW or set(result["strong"]) != set(STAGES)
                    or result["reviews"] or result["rows"] != rows_for(data, result["strong"], {})):
                raise ValueError("弱気の保留と強気の試行記録が一致しません")
        elif len(result["logs"]) != required({d: samples[d]}):
            raise ValueError("試行回数が一致しません")
        for name, item in result["rows"].items():
            votes, peer = item["choices"], item["peer"]
            counts["eligible"] += 1
            for stage, value in votes.items():
                if value == DUPLICATE:
                    counts[stage] += 1
            counts["baseline_varied"] += int(votes["initial"] != votes["response"])
            counts["order_varied"] += int(votes["filtered"] != votes["reverse"])
            if votes["initial"] == votes["response"] == DUPLICATE:
                counts["twice"] += 1
                counts["guided_after_twice"] += int(votes["guided"] == DUPLICATE)
            if name in data["duplicates"]:
                if partial:
                    counts["peer_held"] += 1
                    continue
                if set(peer) != {"initial", *REVIEW}:
                    raise ValueError("弱気の対照が不足しています")
                counts["peer_"+effect(peer)] += 1
    if counts["filtered"] or counts["reverse"]:
        raise ValueError("修正で元の重複が残っています")
    return dict(counts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    audit.options(parser)
    parser.add_argument("--limit", required=True, type=int)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--inspect", action="store_true")
    args = parser.parse_args(argv)
    audit.check(parser, args)
    if args.limit and (args.inspect or not args.codex):
        parser.error("事前確認は上限0。新規試行には公式CLIが必要です")
    bundle = prepare(args)
    root, settings, samples, prior = bundle
    print(prior["mode"], "対象日", sum(bool(v) for _, v in samples.values()),
          "全期間の上限", required(samples), flush=True)
    if args.inspect:
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元のCLI設定と異なります")
        for actor in audit.debate.MODELS:
            chatgpt_research.arguments(exe, "schema", actor)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def progress(day, result, n):
        print(day, result["state"], "新規", n, result.get("stopped_at", ""), flush=True)
    results, n = conduct(bundle, args.limit, runner, progress) if args.limit else replay(bundle, progress)
    print("今回の新規", n)
    if set(samples) != set(results) or any(v["state"] == "held" for v in results.values()):
        return 1
    print(summarize(samples, results))
    print("当初の対話と優先を維持。注文なし")
    return int(any(v["state"] == "partial" for v in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
