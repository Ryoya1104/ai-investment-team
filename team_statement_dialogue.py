"""業績の増減率だけでは伝わらなかった事実を加えたときの反証、応答、再点検。"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re

import chatgpt_research
from earnings_study import read
from swing.forward import digest
import team_exchange as ex
import team_focus_trial as archive
import team_monthly_priority as priority
import team_partial_finance as finance

NAME = "statement-dialogue"
ARMS = ("initial", "added")
PROBES = ("first", "repeat", "reverse")
PARTS = {**{p: "peer" for p in PROBES}, "reply": "original", "after": "peer"}
STAGES = [(arm, stage) for stage in PARTS for arm in ARMS]
EFFECT = ["懸念が強い", "強弱が混在", "補強材料あり", "判断保留"]
REASON = ["売上高", "営業損益", "会計上の注記", "比較の不足"]
CHECK = ["売上高の動き", "営業損益の推移", "注記の影響", "元の主張", "判断保留"]
REPLY = ["懸念を受け止める", "相反する材料を残す", "独立した問題として確認", "判断保留"]
GUIDE = dict(version=1, trial=finance.PLAN, actors=PARTS, order=[list(t) for t in STAGES],
             effect=EFFECT, reason=REASON, check=CHECK, reply=REPLY, changes_priority=False, orders=False)


def source(bundle, snapshot):
    root, _, _, verified, original, _ = bundle
    folder = root.parents[2]
    day = original["date"]
    enriched = read(folder/"publications"/"inputs"/(day+".json"))
    if verified["spec"] != digest(priority.dates.plan(original, enriched, snapshot)):
        raise ValueError("仮条件と決算が同じ時点のものではありません")
    return finance.restore(folder, enriched)


def target(data, details, checks):
    if set(details) != set(checks) or data and set(data["cases"]) != set(checks):
        raise ValueError("会社の対応が一致しません")
    rows, held = {}, {}
    for label, row in details.items():
        if not re.fullmatch("S[0-9]{2}", label) or row["code"] != checks[label]["code"]:
            raise ValueError("当初の記号や会社と異なります")
        if row["state"] != "partial":
            continue
        if checks[label]["screen"]["status"] != "passed":
            held[label] = "仮条件外"
            continue
        case = data["cases"][label]
        claim = data["prior"][label]["強気"]
        if (case["gate"] != "passed" or case["missing"].get("fundamental") != "growth_unavailable"
                or any(k.startswith("F") for k in case["signs"])):
            raise ValueError("当初の業績保留の記録が異なります")
        if claim == ex.SKIP:
            held[label] = "主張なし"
            continue
        if claim not in ex.PRIMARY or case["signs"].get(claim) != 1:
            raise ValueError("強気側の元の根拠が異なります")
        available = [title for key, title in zip(("Sales", "OP"), REASON[:2], strict=True)
                     if row["measures"][key]["state"] == "observed"]
        if not available:
            held[label] = "金額なし"
            continue
        if row["current"] or row["previous"]:
            available.append(REASON[2])
        rows[label] = dict(before=dict(**ex.pack(case), 強気=claim, 見直し条件=ex.CHECKS[claim]),
                           extra=finance.statements(row), available=available)
    return rows, held


def job_name(arm, part):
    return "statement_"+arm+"_"+part


def request(rows, arm, part, rounds, *, reverse_after=False):
    content = {}
    for label, item in rows.items():
        row = content[label] = item["before"].copy()
        if arm == "added":
            row.update(業績の補足=item["extra"])
    data = dict(会社=content)
    guide = ("業績面の評価と上昇仮説全体の評価を分ける。前者は資料内の業績だけで考える。"
             "当初の強気の主張は固定。全体はその主張と日足、業績、不足を合わせて評価。"
             "追跡は研究上の観察対象、慎重は具体的な懸念、決められなければ判断保留。"
             "業績の主な材料は明示された金額の方向または注記のうち一つ。情報がない場合は比較の不足。業績の材料がなければ業績面は判断保留。"
             "金額が未確認の項目はゼロとせず、その項目を主な材料には選ばない。"
             "業績の補足がある場合、Salesは売上高欄、OPは営業損益。比較は公表金額から見た方向だけ。"
             "赤字の縮小は黒字化ではなく、注記が増減に寄与した度合いは不明。空の注記欄から変更を否定しない。"
             "不足の前年同期比は両指標の率がそろわなかったことを示す。"
             "次の確認では、仮説を見直すうえで重要な確認先を一つ選ぶ。未提示の情報も将来の確認先には選べる。")
    if part == "reply":
        guide += "強気側からの応答。反証側を読み、懸念の扱い、最も重要な業績材料と次の確認を答える。"
        data.update(反証側=rounds["first"])
        options = dict(応答=REPLY, 主な材料=REASON, 次の確認=CHECK)
    else:
        guide += "反証側として同じ会社の業績面と仮説全体を検討する。"
        if part == "after":
            guide += "強気側の応答を読んで再検討する。見方を変える理由がなければ維持する。"
            data.update(自分の初回=rounds["first"], 強気側の応答=rounds["reply"])
        options = dict(業績面=EFFECT, 仮説全体=ex.APPRAISE, 主な材料=REASON, 次の確認=CHECK)
    invert = part == "reverse" or (part == "after" and reverse_after)
    return ex.job(job_name(arm, part), guide, data, {k: options for k in rows}, reverse=invert)


def unsupported(sent, arm, rows):
    invalid = []
    for k, row in sent.items():
        known = rows[k]["available"] if arm == "added" else []
        if (row["主な材料"] not in [*known, REASON[-1]]
                or not known and row.get("業績面", "判断保留") != "判断保留"):
            invalid.append(k)
    return invalid


def analyze(rows, rounds):
    if set(rounds) != set(ARMS):
        raise ValueError("業績を補う前後で同じ主張の比較が必要です")
    for arm, group in rounds.items():
        if set(group) != PARTS.keys():
            raise ValueError("同文反復・応答・再点検の記録が不足しています")
        for part, sent in group.items():
            job = request(rows, arm, part, group)
            if (set(sent) != rows.keys() or ex.parsed(job, json.dumps(sent)) != sent
                    or unsupported(sent, arm, rows)):
                raise ValueError("照合できない回答か未提示の業績根拠です")
    results = {}
    for label in rows:
        changes = results[label] = {}
        for field in rounds["initial"]["first"][label]:
            def series(arm):
                return [rounds[arm][p][label][field] for p in PROBES]
            old, new = (series(arm) for arm in ARMS)
            final = [rounds[arm]["after"][label][field] for arm in ARMS]
            stable = all(len(set(values)) == 1 for values in (old, new))
            changes[field] = dict(initial=old, added=new, final=final,
                                  same=stable and old[0] == new[0], moved=stable and old[0] != new[0],
                                  varied=not stable, after_changed=final[0] != final[1],
                                  old_revised=old[0] != final[0], new_revised=new[0] != final[1])
    return results


def examine(rows, call):
    rounds = {arm: {} for arm in ARMS}
    for arm, part in STAGES:
        job = request(rows, arm, part, rounds[arm])
        answers = ex.parsed(job, call(PARTS[part], job))
        invalid = unsupported(answers, arm, rows)
        if answers.keys() != rows.keys() or invalid:
            return dict(state="held", stopped_at=job["name"], unsupported=invalid)
        rounds[arm][part] = answers
    return dict(state="complete", rounds=rounds, rows=analyze(rows, rounds))


def from_priority(bundle, decisions, evidence):
    root, samples, settings, verified, original, _ = bundle
    if (evidence["date"] != original["date"] or evidence["plan"] != finance.PLAN
            or evidence.get("checksum") != digest({k: v for k, v in evidence.items() if k != "checksum"})
            or not set(samples) == evidence["daily"].keys() == decisions.keys() == verified["daily"].keys()):
        raise ValueError("業績の復元と元の主張の時点が異なります")
    packets, excluded = {}, {}
    for d, (plan, data) in samples.items():
        rows, held = target(data, evidence["daily"][d], verified["daily"][d])
        excluded[d] = held
        spec = dict(date=d, initial=decisions[d]["state"], priority=digest(decisions[d]), plan=digest(plan),
                    evidence=digest(evidence), models=list(priority.debate.MODELS), subjects=digest(rows),
                    instructions=digest(GUIDE), held=digest(held), orders=False, changes_priority=False)
        packets[d] = spec, rows
    return root, packets, settings, excluded


def prepare(args):
    bundle = priority.prepare(args)
    decisions, fresh = priority.conduct(bundle)
    if fresh:
        raise ValueError("元の判断を確認してください")
    priority.summarize(bundle[1], decisions)
    return from_priority(bundle, decisions, source(bundle, args.snapshot.isoformat()))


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
    totals = {key: Counter() for key in ("業績面", "仮説全体", "主な材料", "次の確認")}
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
                != [(PARTS[part], job_name(arm, part)) for arm, part in STAGES]
                or any(lg["status"] != "completed" for lg in result["logs"])
                or analyze(data, result["rounds"]) != result["rows"]):
            raise ValueError("未実施、または元の主張や回答が異なります")
        counts.update(days=1, companies=len(data))
        kinds.update(v["before"]["強気"] for v in data.values())
        for row in result["rows"].values():
            for field, values in row.items():
                for k in ("same", "moved", "varied", "after_changed", "old_revised", "new_revised"):
                    totals[field][k] += values[k]
    return dict(counts=dict(counts), claims=dict(kinds), fields={k: dict(v) for k, v in totals.items()})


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
    print("業績の補足", sum(len(v) for _, v in samples.values()), "対象外・主張なし",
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
    print("業績面と上昇仮説を区別。補足による差と応答後の評価を照合。優先の変更・発注なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
