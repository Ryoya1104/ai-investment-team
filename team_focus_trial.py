"""統括が次に確認する先の順序による変動を、同文の反復と分けて検査する。"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path

import chatgpt_research
from earnings_study import read
from swing.forward import digest
import team_dialogue
import team_exchange as ex
import team_extension
import team_history
import team_inputs
import team_monthly_filing_trial as filing
import team_monthly_trial as monthly
import team_synthesis as lead

ACTORS = lead.MODELS
ORDERS = ("debate", "debate_reversed")
MODES = ("original", "repeat", "separate")
FIELDS = lead.QUESTIONS
LIMIT = 2*len(ACTORS)*len(ORDERS)
EXTRA = ("確認先を二つに分けて整理する。強気を見直す条件は、最初の強気の根拠と対で必ず別欄に残る。"
         "独立して点検したい弱点は「重視する懸念」に残す。両方とも保存されるので、"
         "「次の確認」は次の観測で何を調べれば支持を見直す判断に一番役立つかを基準に1つ選ぶ。"
         "強気側、重視した懸念、別の懸念のいずれでもよく、判断できないなら留保。"
         "候補の記号・提示順では決めない。")


def original(material, rounds):
    discussion = {}
    for label, row in material.items():
        topics = discussion[label] = {}
        for key in row["論点"]:
            n = label+"_"+key
            topics[key] = dict(判定甲=rounds["own"][n], 判定乙=rounds["opponent"][n],
                               強気の応答=rounds["response"][n], 応答を受けた乙=rounds["after"][n])
    return {order: lead.request(material, discussion, order) for order in ORDERS}


def prepare(test, rounds, logs):
    if test["state"] == "not_applicable" and not test["rows"]:
        return {}
    if test["state"] != "complete" or not test["topics"]:
        raise ValueError("比較に必要な統括の元の回答がありません")
    topics = test["topics"]
    requests = original(topics, rounds)
    initial = {a: {} for a in ACTORS}
    for actor in ACTORS:
        if set(test["rows"][actor]) != set(topics):
            raise ValueError("当初の対象が異なります")
        for index, order in enumerate(ORDERS):
            job = requests[order]
            matches = [v for v in logs if v["actor"] == actor and v["name"] == order]
            if len(matches) != 1 or matches[0]["request"] != digest(job):
                raise ValueError("同文での再試行ができません")
            answers = {k: {f: row[f]["values"][index+2] for f in FIELDS}
                       for k, row in test["rows"][actor].items()}
            if not answers or answers != ex.parsed(job, json.dumps(answers)):
                raise ValueError("元の選択肢と回答に差があります")
            initial[actor][order] = answers
    return dict(topics=topics, jobs=requests, initial=initial)


def request(data, order, mode):
    job = data["jobs"][order]
    text = job["prompt"]
    if mode == "separate":
        marker = "\n資料 "
        if text.count(marker) != 1:
            raise ValueError("資料と質問文を区切れません")
        text = text.replace(marker, EXTRA+marker)
    elif mode != "repeat":
        raise ValueError("対象外の検査条件です")
    return dict(job, name=mode+"_"+order, prompt=text)


def relation(topic, answer):
    choice = answer["次の確認"]
    if choice == ex.SKIP:
        return "skip"
    if choice == topic["強気"]:
        return "claim"
    if choice not in topic["論点"]:
        raise ValueError("元の議論にない確認先です")
    return "main" if choice == answer["重視する懸念"] else "other"


def analyze(topics, turns, *, modes=MODES):
    rows = {}
    for k, topic in topics.items():
        checks = rows[k] = {}
        for mode in modes:
            batch = turns[mode]
            values = {f: {a: [batch[a][order][k][f] for order in ORDERS] for a in ACTORS} for f in FIELDS}
            metrics = {}
            for field, by in values.items():
                a, b = (by[name] for name in ACTORS)
                metrics[field] = dict(any_order=a[0] != a[1] or b[0] != b[1],
                                      order_a=a[0] != a[1], order_b=b[0] != b[1],
                                      models=a != b, unanimous=len(set(a+b)) == 1)
            choices = [relation(topic, batch[actor][o][k]) for actor in ACTORS for o in ORDERS]
            split = any(set(choices[i:i+2]) in ({"claim", "main"}, {"claim", "other"}) for i in (0, 2))
            checks[mode] = dict(metrics=metrics, choices=dict(Counter(choices)), split=split)
    return rows


def summary(items):
    output = {}
    for mode in MODES:
        fields = {}
        for key in FIELDS:
            counts = Counter()
            for item in items:
                counts.update({k: int(v) for k, v in item[mode]["metrics"][key].items()})
            fields[key] = dict(counts)
        counts = Counter()
        for row in items:
            counts.update(row[mode]["choices"])
        output[mode] = dict(fields=fields, choices=dict(counts), split=sum(r[mode]["split"] for r in items))
    changes = {}
    for a, b in (("original", "repeat"), ("original", "separate"), ("repeat", "separate")):
        pairs = Counter()
        for row in items:
            x, y = (row[m]["metrics"]["次の確認"]["any_order"] for m in (a, b))
            pairs["both" if x and y else "resolved" if x else "appeared" if y else "neither"] += 1
        changes[a+"_"+b] = dict(pairs)
    return dict(companies=len(items), conditions=output, changes=changes)


def study(data, call):
    turns = {"original": data["initial"], "repeat": {}, "separate": {}}
    for i, actor in enumerate(ACTORS):
        for mode in ("repeat", "separate"):
            turns[mode][actor] = {}
        for j, order in enumerate(ORDERS):
            for mode in (("repeat", "separate") if i == j else ("separate", "repeat")):
                job = request(data, order, mode)
                result = ex.parsed(job, call(actor, job))
                if set(result) != set(data["topics"]):
                    return dict(state="held", stopped_at=actor+"/"+job["name"])
                turns[mode][actor][order] = result
    rows = analyze(data["topics"], turns)
    return dict(state="complete", turns=turns, rows=rows, totals=summary(list(rows.values())))


def inputs(args):
    root = team_inputs.private_folder(args.folder)
    if args.input:
        plan, cases, first, notes = team_extension.baseline(root, args.input)
        peer = team_history.MODELS[1]
        if plan["model"] != team_history.MODELS[0]:
            raise ValueError("当初のモデルが異なります")
        prior, _ = lead.evaluate(root, plan, cases, first, notes, peer)
        discussion, _ = team_dialogue.evaluate(root, plan, cases, first, notes, peer)
        snapshot = team_inputs.load(args.input)
        day = snapshot["date"]
        reports = {day: dict(state="complete", test=prior, dialogue=discussion, logs=prior.get("logs", []))}
        source = dict(date=day, packets={day: snapshot["report"]}, overlap=[])
        settings, location, mode = plan["settings"], root, "live"
    else:
        if args.archive:
            ref, _ = filing.load(args)
            reports = ref.verified()
            source, location, mode = ref.enriched, root / "publications", "filing"
        else:
            items = monthly.load(root, args.from_month, args.as_of, args.prior)
            reports = monthly.verified_results(root, items)
            source, location, mode = items[0], root, "chart"
        settings = read(root / "execution" / (source["date"] + ".json"))["settings"]
    packets = {}
    for d, group in source["packets"].items():
        prior = reports[d]
        if prior["state"] in ("held", "no_candidates"):
            data = {}
        elif prior["state"] == "complete":
            data = prepare(prior["test"], prior["dialogue"].get("rounds", {}),
                           prior["logs"] + prior.get("reused", []))
        else:
            raise ValueError("元の対話が確定していません")
        spec = dict(date=d, version=1, mode=mode, kind="focus-choice", source=digest(group),
                    report=digest(prior), subjects=digest(data), models=list(team_history.MODELS),
                    initial=prior["state"], instructions=digest(EXTRA), priority=False, orders=False)
        packets[d] = spec, data
    return location / "choice" / source["date"], packets, settings, source


def run(root, packets, settings, limit, runner, through, progress, *, name, instructions, per_day, experiment):
    if (type(limit) is not int or not 0 <= limit <= per_day*len(packets)
            or limit and not runner or through and through not in packets):
        raise ValueError("日付、実行元または依頼上限が不正です")
    results, fresh = {}, 0
    for day, (spec, data) in sorted(packets.items()):
        if (spec["date"] != day or spec["subjects"] != digest(data) or spec["instructions"] != digest(instructions)
                or spec["models"] != list(team_history.MODELS)):
            raise ValueError("同じ候補・当初資料・モデルの組で再検査できません")
        if data:
            if fresh == limit and limit and not (root / day / name / "protocol" / (day+".json")).exists():
                break
            plans = [dict(date=day, settings=settings, kind=name, model=k) for k in team_history.MODELS]
            result, count = team_extension.paired(root / day, *plans, name, spec,
                                                  lambda call: experiment(data, call), limit-fresh, runner)
        else:
            result, count = dict(state="not_applicable", rows={}, initial=spec["initial"]), 0
        fresh += count
        results[day] = result
        if progress:
            progress(day, result, count)
        if day == through or result["state"] == "held":
            break
    return results, fresh


def conduct(root, packets, settings, limit=0, runner=None, through=None, progress=None):
    return run(root, packets, settings, limit, runner, through, progress, name="focus",
               instructions=EXTRA, per_day=LIMIT, experiment=study)


def aggregate(results, overlap, *, score=summary):
    if any(v["state"] not in ("complete", "not_applicable") for v in results.values()):
        raise ValueError("回答の保留は比較結果にできません")
    return {scope: score([row for d, r in results.items() if scope == "full" or d not in overlap
                         for row in r["rows"].values()]) for scope in ("full", "new_dates")}


def options(parser):
    parser.add_argument("--folder", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--input", type=Path)
    mode.add_argument("--from-month", type=date.fromisoformat)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--prior", type=Path)
    parser.add_argument("--snapshot", type=date.fromisoformat)
    parser.add_argument("--archive", type=Path)


def check(args, parser):
    if args.input and any((args.as_of, args.prior, args.archive, args.snapshot)):
        parser.error("実測時には元の入力と保存先を指定してください")
    if not args.input and (not args.as_of or bool(args.archive) != bool(args.snapshot)):
        parser.error("月初は集計日と、決算追加時は保存先と履歴取得日を指定してください")


def execute(argv, description, load, perform, per_day, score):
    parser = argparse.ArgumentParser(description=description)
    options(parser)
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--inspect", action="store_true")
    parser.add_argument("--codex", type=Path)
    args = parser.parse_args(argv)
    check(args, parser)
    if args.limit and (not args.codex or args.inspect) or args.inspect and args.through:
        parser.error("新規依頼は公式CLIで実行し、事前確認は上限0で行ってください")
    root, packets, settings, source = load(args)
    if args.inspect:
        active = [len(d["topics"]) for s, d in packets.values() if d]
        print("元の依頼と照合", len(active), "日", sum(active), "社、追加依頼の予定", len(active)*per_day)
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("使用した実行元・設定が異なります")
        for model in team_history.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def show(day, result, count):
        print(day, result["state"], result.get("stopped_at", ""), "新規", count, flush=True)
    end = args.through.isoformat() if args.through else None
    results, count = perform(root, packets, settings, args.limit, runner, end, show)
    print("今回の新規", count)
    if (end or max(packets)) not in results or any(v["state"] == "held" for v in results.values()):
        return 1
    if len(results) == len(packets):
        for scope, report in aggregate(results, source["overlap"], score=score).items():
            print(scope, report["companies"], "件")
            for k, row in report["conditions"].items():
                extra = row["choices"] if "choices" in row else row["changes"].get("重視する懸念", "比較元")
                print(k, row["fields"]["次の確認"], extra)
    return 0


def main(argv=None):
    return execute(argv, __doc__, inputs, conduct, LIMIT, summary)


if __name__ == "__main__":
    raise SystemExit(main())
