"""当初の再応答と全論点での応答を、同じ主張・同じ反証の範囲で対応づける。"""
from __future__ import annotations

import argparse
from collections import Counter
import json

from swing.forward import digest
import team_dialogue as talk
import team_exchange as ex
import team_session
import team_support_check as check


def recreate(cases, team):
    if set(cases) != set(team):
        raise ValueError("再応答の対象が異なります")
    prior, bears, replies = {}, {}, {}
    for label, row in team.items():
        claim = row["強気"]
        prior[label] = dict(専門=row["専門"], 強気=claim, 見直す条件=ex.CHECKS.get(claim, ex.SKIP))
        if claim == ex.SKIP:
            if row.get("弱気") or row.get("再応答"):
                raise ValueError("主張がないのに反証があります")
            continue
        if claim not in ex.positives(cases[label]):
            raise ValueError("主張の根拠が異なります")
        bears[label] = row["弱気"]
        key, response = bears[label][ex.FOCUS], row.get("再応答")
        if key == ex.SKIP:
            if response:
                raise ValueError("主な反証の留保に再応答があります")
            continue
        if (key not in ex.objections(cases[label]) or not response or key != response["応答対象"]):
            raise ValueError("再応答と反証の対応が異なります")
        replies[label] = response
    jobs = []

    def respond(job):
        jobs.append(job)
        return json.dumps({k: {f: a[f] for f in ("応答", "追加根拠")} for k, a in replies.items()})

    if ex.reply(cases, prior, bears, respond) != replies or len(jobs) != int(bool(replies)):
        raise ValueError("当初の再応答を再現できません")
    return (jobs[0] if jobs else None), replies


def paired(label, case, first, result, original, proof):
    company = proof["companies"][label]
    claim = first["強気"]
    base = dict(code=company["code"], name=company["name"], claim=claim)
    if not first.get("再応答"):
        return dict(base, status="no_claim" if claim == ex.SKIP else "deferred")
    answer = first["再応答"]
    key, support = answer["応答対象"], answer["追加根拠"]
    options = original["schema"]["properties"][label]["properties"]["追加根拠"]["enum"]
    topic = result["topics"][label]
    if claim != topic["強気"] or key not in topic["論点"]:
        raise ValueError("全論点の対象に主な反証がありません")
    for k in (key, claim):
        if topic["根拠資料"][k] != ex.observation(case, k):
            raise ValueError("強気の主張・指摘の比較が異なります")
    turn = label+"_"+key
    rounds = result["rounds"]
    words = rounds["response"][turn]["応答"]
    alternative = (check.pairs.support(key, words, claim, case)
                   if words.startswith(talk.REPLY) else ex.SKIP)
    if words not in (talk.ADMIT, talk.RESERVE, talk.SEPARATE) and alternative == ex.SKIP:
        raise ValueError("未対応の応答です")
    if support not in options or alternative not in options:
        raise ValueError("当初の反論で選べない根拠があります")
    links = [(v["stage"], v["right"]) for v in proof["items"] if v["label"] == label and v["left"] == key]
    matching = [(step, k) for step, k in (("initial", support), ("dialogue", alternative)) if k != ex.SKIP]
    if sorted(links) != sorted(matching):
        raise ValueError("当初と全論点の根拠の数・対応が異なります")
    eligible = claim == "B1" and "T1" in options
    if eligible and not company["high"]:
        raise ValueError("高値更新と25日線の照合が必要です")
    return dict(base, status="compared", focus=key, initial=answer["応答"], support=support,
                choices=options, reply=words, alternative=alternative, eligible=eligible,
                duplicate=eligible and support == "T1", later_duplicate=eligible and alternative == "T1",
                peer={k: rounds[k][turn] for k in ("opponent", "control", "after")})


def inspect_day(material, result, proof, logs):
    if not material:
        if proof["companies"] or proof["items"]:
            raise ValueError("対象のない日に結果があります")
        return {}
    cases, team = material["cases"], material["team"]
    if set(proof["companies"]) != set(cases):
        raise ValueError("当初の銘柄と照合記録が異なります")
    job, replies = recreate(cases, team)
    matching = [j for j in logs if j["name"] == "reply" and j.get("actor", "original") == "original"]
    if len(matching) != int(bool(job)) or job and (
            matching[0]["status"] != "completed" or matching[0]["request"] != digest(job)):
        raise ValueError("最初の再応答の依頼記録が異なります")
    rows = {k: paired(k, case, team[k], result, job, proof) for k, case in cases.items()}
    if sum(v["status"] == "compared" for v in rows.values()) != len(replies):
        raise ValueError("対応する再応答が不足しています")
    return dict(request=digest(job) if job else None, rows=rows)


def counts(daily):
    rows = [r for d in daily.values() for r in d.get("rows", {}).values()]
    checked = [r for r in rows if r["status"] == "compared"]
    pairs = Counter((r["support"] != ex.SKIP, r["alternative"] != ex.SKIP) for r in checked)
    return dict(total=len(rows), status=dict(Counter(r["status"] for r in rows)),
                initial_only=pairs[True, False], dialogue_only=pairs[False, True],
                neither=pairs[False, False], both=pairs[True, True],
                same=sum(r["support"] != ex.SKIP and r["support"] == r["alternative"] for r in checked),
                eligible=sum(r["eligible"] for r in checked), duplicate=sum(r["duplicate"] for r in checked),
                later_duplicate=sum(r["later_duplicate"] for r in checked),
                both_duplicate=sum(r["duplicate"] and r["later_duplicate"] for r in checked))


def examine(args):
    logs = {}

    def remember(results):
        for day, report in results.items():
            logs[day] = report.get("logs", []) + report.get("reused", [])

    root, settings, packets, results, prior = check.inspect(args, observe=remember)
    if args.input:
        snapshot, _, first, _, _ = check.debate.live_records(args, args.folder)
        if digest(first) != packets[snapshot["date"]][0]["report"]:
            raise ValueError("当初の検査が入れ替わっています")
        remember({snapshot["date"]: first})
    daily = {d: inspect_day(data, results[d], prior["daily"][d], logs[d])
             for d, (_, data) in packets.items()}
    report = dict(date=prior["date"], mode=prior["mode"], original=digest(prior), daily=daily,
                  counts=counts(daily), calls=0, orders=False)
    return root, settings, packets, results, dict(report, checksum=digest(report))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    check.options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    check.check(parser, args)
    root, *_, report = examine(args)
    team_session.fixed(root/"first-reply", report["date"], report, args.save)
    print("主な反証と同じ論点での比較", report["mode"], report["date"], report["counts"])
    print("問いの示し方が異なります。追加のモデル依頼・優先変更・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
