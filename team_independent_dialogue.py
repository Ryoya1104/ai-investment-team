"""リスク担当の独立確認でだけ挙がった、未検討の材料を元の主張と照合する。"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
import re

import chatgpt_research
from swing.forward import digest
import team_exchange as ex
import team_focus_trial as archive
import team_monthly_priority as priority
import team_risk_notes as notes

NAME = "independent-dialogue"
STAGES = dict(own="original", opponent="peer", control="peer", answer="original", after="peer")
QUESTIONS = dict(R1="前日の25日線への接触や回復と、今回の主張は何を共通に使っているか",
                 R2="5営業日の値動きは当初の主張と矛盾するか。期間や出所は同じか",
                 fundamental="比較できない業績が、当初の主張のどこまでを左右するか",
                 news="この期間の対象開示に関する情報から、当初の主張の何が確かめられるか")
CHECKS = dict(R1="以降の終値が候補日前日の25日線を保つか",
              R2="以降の終値が候補日の5営業日前の終値を超えるか",
              fundamental="同じ会計基準・連結区分・期間で前年同期の実績と比較できるか",
              news="対象開示の有無と、出た場合に本文から業績への影響が分かるか")
CLAIM = "元の主張"
ISSUE = "指摘した点"
BOTH = "両方"
UNSURE = "判断保留"
NEXT = [CLAIM, ISSUE, BOTH, UNSURE]
RESPONSE = ["懸念として残す", "主張と切り分けて残す", UNSURE]
SUPPORT = "関連する観測・"
GUIDE = dict(version=1, stages=STAGES, questions=QUESTIONS, checks=CHECKS, next=NEXT, answers=RESPONSE,
             blind_only=True, prior_topic=False, orders=False, changes_priority=False)


def angles(case, key):
    if key in ("R1", "R2"):
        return {key: ex.observation(case, key)}
    if key != "資料不足":
        return {}
    return {topic: text for topic, text in ex.pack(case)["不足"].items() if topic in QUESTIONS}


def select(cases, prior, reviews):
    passed = {k for k, case in cases.items() if case["gate"] == "passed"}
    if not passed <= reviews.keys() or not passed <= prior.keys():
        raise ValueError("通過した会社の点検記録が必要です")
    active, held = {}, {}
    for label in sorted(passed):
        if not re.fullmatch("S[0-9]{2}", label):
            raise ValueError("会社記号が不正です")
        case, note = cases[label], reviews[label]
        claim = prior[label]["強気"]
        if (claim != ex.SKIP and (claim not in ex.PRIMARY or case["signs"].get(claim) != 1)
                or note["forced"] or len(note["before"]) != len(note["after"])):
            raise ValueError("元の主張と比較の対応を確認してください")
        before, after = [{x["注目"] for x in note[k]} for k in ("before", "after")]
        if not before or not after or set(note["notes"]) != before | after:
            raise ValueError("リスク担当の注目と材料が異なります")
        for key in sorted(before-after):
            row = note["notes"][key]
            if row["covered"]:
                continue
            if row["title"] != notes.material(case, key):
                raise ValueError("元の指摘と表示が合いません")
            name = label+"_"+key
            topics = angles(case, key)
            if claim == ex.SKIP or not topics:
                held[name] = "主張なし" if claim == ex.SKIP else "対象外"
                continue
            for k, fact in sorted(topics.items()):
                active[label+"_"+k] = dict(company=label, key=key, topic=k, fact=fact, claim=claim,
                                             observations=ex.observations(case))
    return active, held


def choices(item):
    if item["topic"] in ("fundamental", "news"):
        return ["主張の裏付けが不足", "別の裏付けが不足", "直接は関係しない", UNSURE]
    return ["継続には懸念", "主張と整合", "同じ情報が重なる", "別の期間や出所の論点", UNSURE]


def supports(item):
    if item["topic"] not in ("R1", "R2"):
        return []
    claim = item["claim"]
    allowed = ("T1", "T2", "T3", "T4", "B1")
    return [SUPPORT+k for k in allowed if k != claim and not {k, claim} == {"B1", "T1"}
            and item["observations"].get(k) == ex.observation(dict(signs={k: 1}), k)]


def materials(subjects):
    rows = {}
    for name, item in subjects.items():
        observed, claim, key = item["observations"], item["claim"], item["topic"]
        rows[name] = dict(当初の主張=claim, 比較=observed, 指摘した点=item["fact"], 問い=QUESTIONS[key],
                          元の主張を見直す条件=ex.CHECKS[claim], 指摘した点の確認=CHECKS[key])
    return rows


def request(stage, subjects, rounds):
    data = dict(対象=materials(subjects))
    guide = ("当初の比較が成立したという事実と、それが今後も続くという仮説は別。"
             "資料不足では主張自体の裏付けと、別の角度から補強するための資料を区別する。"
             "直近の対象開示がないことは収集失敗を意味しない。"
             "R1は前日の平均線、T1は当日の平均線。R2は5日前との比較で将来の値動きは分からない。"
             "同じ日足を別の票として扱わない。"
             "次の確認は今後、元の主張が崩れる条件、指摘した点の確認、両方、判断保留から選ぶ。")
    if stage == "answer":
        guide += ("強気側として反証側に応答する。懸念が残るか、切り分けるか、保留かを返す。"
                  "既知の材料から別の観測が論点に直接関係するときはその記号も選べる。"
                  "この場合も懸念は解消されず、独立した根拠には数えない。")
        data.update(当初側の検討=rounds["own"], 反証側の検討=rounds["opponent"])
        choices_by_item = {k: dict(応答=RESPONSE+supports(v), 次の確認=NEXT) for k, v in subjects.items()}
    else:
        guide += ("当初の強気仮説の弱点を検討する。各指摘について、どう捉えたかを理由に即して一つ、"
                  "それとは別に、次の確認を一つ選ぶ。主張と整合しても新しい裏付けになるとは限らない。")
        if stage == "after":
            data.update(自分の検討=rounds["opponent"], 強気側の応答=rounds["answer"])
            guide += "応答を読んで再検討する。相手の意見に合わせず、変える根拠がなければ初回の判断を維持する。"
        choices_by_item = {k: dict(見方=choices(v), 次の確認=NEXT) for k, v in subjects.items()}
    return ex.job("independent_"+stage, guide, data, choices_by_item)


def checked(subjects, rounds):
    if set(rounds) != STAGES.keys() or not subjects:
        raise ValueError("独立回答または応答がありません")
    for stage, responses in rounds.items():
        job = request(stage, subjects, rounds)
        if set(responses) != subjects.keys():
            raise ValueError("当初の材料と回答が一致しません")
        for key, row in responses.items():
            options = job["schema"]["properties"][key]["properties"]
            if row.keys() != options.keys() or any(v not in options[k]["enum"] for k, v in row.items()):
                raise ValueError("提示していない根拠が含まれます")
    result = {}
    for key in subjects:
        left, right, again, after = (rounds[s][key] for s in ("own", "opponent", "control", "after"))
        result[key] = {
            k: dict(agree=left[k] == right[k], stable=again[k] == right[k],
                    moved=right[k] != after[k], still_different=after[k] != left[k])
            for k in right}
    return result


def examine(subjects, call):
    rounds = {}
    for stage, role in STAGES.items():
        job = request(stage, subjects, rounds)
        answers = ex.parsed(job, call(role, job))
        if answers.keys() != subjects.keys():
            return dict(state="held", stopped_at=stage)
        rounds[stage] = answers
    return dict(state="complete", rows=checked(subjects, rounds), rounds=rounds)


def from_priority(bundle, decisions, reviews):
    root, samples, settings, *_ = bundle
    if set(samples) != reviews.keys() or set(samples) != decisions.keys():
        raise ValueError("優先と独立確認の日が一致しません")
    packets, omitted = {}, {}
    for day, (plan, data) in samples.items():
        if data:
            active, held = select(data["cases"], data["prior"], reviews[day])
        elif reviews[day]:
            raise ValueError("仮条件内の候補がいない日に議論があります")
        else:
            active, held = {}, {}
        omitted[day] = held
        spec = dict(date=day, initial=decisions[day]["state"], priority=digest(decisions[day]),
                    plan=digest(plan), reviews=digest(reviews[day]), models=list(priority.debate.MODELS),
                    subjects=digest(active), held=digest(held), orders=False,
                    instructions=digest(GUIDE), changes_priority=False)
        packets[day] = spec, active
    return root, packets, settings, omitted


def prepare(args):
    bundle = priority.prepare(args)
    results, fresh = priority.conduct(bundle)
    if fresh:
        raise ValueError("元の判断が必要です")
    return from_priority(bundle, results, notes.monthly(bundle, results))


def required(samples):
    return sum(bool(row) for _, row in samples.values())*len(STAGES)


def conduct(bundle, limit=0, runner=None, progress=None):
    root, samples, settings, _ = bundle
    if limit > required(samples):
        raise ValueError("全対象の上限を超えています")
    return archive.run(root, samples, settings, limit, runner, None, progress, name=NAME,
                       instructions=GUIDE, per_day=len(STAGES), experiment=examine)


def summarize(bundle, results):
    _, samples, _, omitted = bundle
    if set(samples) != set(results) or set(samples) != set(omitted):
        raise ValueError("全対象日が必要です")
    counts, kinds = Counter(), Counter()
    totals = {key: Counter() for key in ("見方", "次の確認")}
    for d, (plan, data) in samples.items():
        result = results[d]
        if plan["held"] != digest(omitted[d]) or plan["subjects"] != digest(data):
            raise ValueError("選定と対象外の記録を確認してください")
        counts.update(omitted[d].values())
        if not data:
            if result["state"] != "not_applicable":
                raise ValueError("対象のない日の記録です")
            continue
        if (result["state"] != "complete" or result["date"] != d or result["protocol"] != digest(plan)
                or [(e["actor"], e["name"]) for e in result["logs"]]
                != [(role, "independent_"+name) for name, role in STAGES.items()]
                or any(lg["status"] != "completed" for lg in result["logs"])
                or checked(data, result["rounds"]) != result["rows"]):
            raise ValueError("未実施、または元の主張や回答が異なります")
        counts.update(days=1, companies=len({v["company"] for v in data.values()}),
                      raw=len({(v["company"], v["key"]) for v in data.values()}), questions=len(data))
        kinds.update(v["topic"] for v in data.values())
        for row in result["rows"].values():
            for key, changes in row.items():
                totals[key].update(changes)
                totals[key]["moved_on_stable"] += changes["stable"] and changes["moved"]
    return dict(counts=dict(counts), kinds=dict(kinds), fields={k: dict(v) for k, v in totals.items()})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    priority.dates.filings.add_options(parser)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--inspect", action="store_true")
    args = parser.parse_args(argv)
    if args.limit < 0 or args.limit and (args.inspect or not args.codex):
        parser.error("照合時は上限0。新規実行には公式CLIを指定してください")
    bundle = prepare(args)
    _, samples, settings, held = bundle
    print("独立確認の補足", sum(len(v) for _, v in samples.values()), "対象外・主張なし",
          sum(map(len, held.values())), "新規上限", required(samples), flush=True)
    if args.inspect:
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元のCLI設定と一致しません")
        for model in priority.debate.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def progress(day, result, n):
        print(day, result["state"], result.get("stopped_at", ""), "新規", n, flush=True)
    results, n = conduct(bundle, args.limit, runner, progress)
    print("今回の新規", n)
    if set(results) != set(samples) or any(r["state"] == "held" for r in results.values()):
        return 1
    print(summarize(bundle, results))
    print("指摘ごとの見方と次の確認。独立回答と再判定の比較。優先の変更・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
