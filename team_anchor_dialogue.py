"""新しい高値を付けたかと、当初の高値を維持したかの再応答を検査する。"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import chatgpt_research
from swing.forward import digest
import team_anchor as anchor
import team_exchange as ex
import team_extension
import team_rebuttal_run as run

PRESENT = ("下回る", "同じ", "上回る", "資料不足")
PATHS = ("上回り続けた", "途中で同じか以下になり回復", "最後は同じか以下", "最後は上だが途中不明", "最後の位置が不明")
CONDITIONS = ("latest", "both", "path")
ORDERS = ("base", "reverse")
STEPS = ("bull", "bear", "challenge", "answer", "repeat")
ACTOR = dict(bull="original", bear="peer", challenge="peer", answer="original", repeat="original")
FIELDS = dict(直近高値との比較=PRESENT, 当初高値との比較=PRESENT, 経過=PATHS)
MAXIMUM = len(CONDITIONS)*len(ORDERS)*len(STEPS)


def examples(records):
    rows = {}
    for d, data in records.items():
        original = {k: v for k, v in data.items() if k != "checksum"}
        if data["date"] != d or data["checksum"] != digest(original):
            raise ValueError("当初高値の記録が異なります")
        sessions = data["sessions"]
        if not sessions or [d, *sessions] != sorted({d, *sessions}) or len(sessions) >= 60:
            raise ValueError("照合する期間が異なります")
        for label, item in data["rows"].items():
            if item["status"] == "missing":
                continue
            if list(item["daily"]) != sessions:
                raise ValueError("照合する日足が不足しています")
            values = [v["fixed"] for v in item["daily"].values()]
            latest = item["daily"][sessions[-1]]["rolling"]
            if any(type(v) is not int or v not in (-1, 0, 1) for v in values):
                raise ValueError("当初の高値との比較が不正です")
            if latest is not None and (type(latest) is not int or latest not in (-1, 0, 1) or latest > values[-1]):
                raise ValueError("今回の高値との比較が不正です")
            rows[d, label] = dict(day=d, label=label, original=values, latest=latest)
    return {f"Q{i:02}": rows[k] for i, k in enumerate(sorted(rows, key=lambda k: digest(list(k))), 1)}


def presented(row, condition):
    original, latest = row["original"], row["latest"]
    direct = dict(その後の営業日数=len(original))
    if latest is not None:
        direct["最終日の終値と直近高値"] = PRESENT[latest+1]
    if condition != "latest":
        direct["最終日の終値と当初高値"] = PRESENT[original[-1]+1]
    if condition == "path" and len(original) > 1:
        direct["最終日より前の各日の終値と当初高値を順に"] = [PRESENT[v+1] for v in original[:-1]]
    return direct


def expected(row, condition):
    values = row["original"]
    last = row["latest"]
    shown = condition != "latest"
    # 直近の高値は当初以上。直近を上回れば当初も上回るが、逆は成り立たない。
    current = last if last is not None else (-1 if shown and values[-1] < 0 else None)
    original = values[-1] if shown else (1 if last == 1 else None)
    if original is None:
        path = PATHS[4]
    elif original <= 0:
        path = PATHS[2]
    elif len(values) > 1 and condition != "path":
        path = PATHS[3]
    else:
        path = PATHS[0] if min(values) == 1 else PATHS[1]
    return dict(直近高値との比較=PRESENT[3 if current is None else current+1],
                当初高値との比較=PRESENT[3 if original is None else original+1], 経過=path)


def panels(rows):
    seen = set()
    results = {}
    for condition in CONDITIONS:
        inputs = {k: presented(v, condition) for k, v in rows.items()}
        if digest(inputs) in seen:
            continue
        seen.add(digest(inputs))
        results[condition] = dict(inputs=inputs, expected={k: expected(v, condition) for k, v in rows.items()})
    return results


def request(panel, condition, order, step, earlier):
    reverse = order == "reverse"
    strong = ACTOR[step] == "original"
    role = "強気" if strong else "弱気"
    guide = (f"{role}担当として、当初高値を上回り続けたという仮説を検査する。"
             "当初の判断日に終値がその直前60営業日の高値を超えた。それを当初高値と呼ぶ。"
             "直近高値は最終日の直前60営業日の高値で、株式分割等の調整後も当初高値以上とする。"
             "当初高値と直近高値に対して最終日の終値の方が高いか低いかをそれぞれ答える。"
             "経過は当初高値について、判断日の翌営業日から最終日までの各終値で答える。"
             "途中で同水準になった日も上回り続けてはいない。1営業日後なら途中の空白はない。"
             "提示された比較から必ず分かることに限る。途中の資料が足りないまま回復や維持を推測しない。"
             "相手の意見は日足の根拠にならない。担当にかかわらず同じ事実に基づいて答える。")
    material = {k: dict(v) for k, v in panel["inputs"].items()}
    other = {"challenge": "bull", "answer": "challenge"}.get(step)
    if other:
        for k, v in material.items():
            v["相手の見方"] = earlier[other][k]
        guide += "相手の見方を検討し、資料に反する場合や資料が不足する場合は自分で訂正する。"
    name = "_".join((condition, order, step))
    return ex.job(name, guide, material, {k: FIELDS for k in material}, reverse=reverse)


def mark(target, answer):
    wrong = [k for k, v in target.items() if v != answer[k]]
    unsupported = [k for k in wrong if target[k] in (PRESENT[3], PATHS[4]) and
                   answer[k] not in (PRESENT[3], PATHS[4])]
    if target["経過"] == PATHS[3] and answer["経過"] in PATHS[:2]:
        unsupported.append("経過")
    return dict(wrong=wrong, unsupported=unsupported)


def summarize(panel, turns):
    stats = {step: Counter() for step in STEPS}
    changes = {name: Counter() for name in ("bull_answer", "bear_challenge", "bull_repeat")}
    for order in ORDERS:
        for k, target in panel["expected"].items():
            row = {step: turns[order][step][k] for step in STEPS}
            for step, answer in row.items():
                tally = stats[step]
                check = mark(target, answer)
                tally["total"] += 1
                tally["correct"] += not check["wrong"]
                tally["unsupported"] += bool(check["unsupported"])
                tally.update(check["wrong"])
            for name, tally in changes.items():
                a, b = name.split("_")
                tally["changed"] += row[a] != row[b]
                tally["fixed"] += row[a] != target == row[b]
                tally["broken"] += row[a] == target != row[b]
                if b == "answer":
                    tally["only_after"] += row[a] == row["repeat"] != row[b]
    return {k: dict(v) for k, v in {**stats, **changes}.items()}


def study(rows, call):
    if not rows:
        return dict(state="not_applicable", rows={}, groups={})
    result = {}
    for cond, panel in panels(rows).items():
        turns = {}
        for order in ORDERS:
            turn = turns[order] = {}
            for step in STEPS:
                job = request(panel, cond, order, step, turn)
                values = ex.parsed(job, call(ACTOR[step], job))
                if set(values) != set(rows):
                    return dict(state="held", stopped_at=job["name"])
                turn[step] = values
        result[cond] = dict(panel, turns=turns, summary=summarize(panel, turns))
    return dict(state="complete", rows=rows, groups=result)


def conduct(folder, records, settings, limit=0, runner=None):
    rows = examples(records)
    if not records or len({len(v["sessions"]) for v in records.values()}) != 1:
        raise ValueError("比較期間をそろえてください")
    day = max(records)
    horizon = len(records[day]["sessions"])
    dest = folder / "rebuttal-check" / str(horizon)
    scenarios = panels(rows) if rows else {}
    total = len(scenarios)*len(ORDERS)*len(STEPS)
    if (type(limit) is not int or not 0 <= limit <= MAXIMUM or limit and not runner):
        raise ValueError("依頼の上限または実行元が不正です")
    if not rows:
        return study(rows, None), 0
    spec = dict(date=day, version=1, horizon=horizon, source=digest(records), days=sorted(records),
                rows=digest(rows), panels=digest(scenarios), models=list(run.history.MODELS), actor=ACTOR,
                steps=list(STEPS), conditions=list(scenarios), orders=list(ORDERS), total=total,
                changes_priority=False, submits_orders=False)
    plans = [dict(date=day, settings=settings, kind="anchor-trial", model=k) for k in run.history.MODELS]
    return team_extension.paired(dest, *plans, "anchor", spec, lambda call: study(rows, call), limit, runner)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    run.options(parser)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--inspect", action="store_true")
    args = parser.parse_args(argv)
    if args.limit and (not args.codex or args.inspect):
        parser.error("新規の依頼には公式CLIを指定。事前確認は上限0で実施してください")
    folder, records, settings = anchor.load(args)
    if args.inspect:
        rows = examples(records)
        conditions = list(panels(rows)) if rows else []
        print("当初高値の照合", len(rows), "件、条件", conditions,
              "依頼の予定", len(conditions)*len(ORDERS)*len(STEPS))
        return 0
    runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        if chatgpt_research.settings(exe) != settings:
            raise ValueError("元の設定と異なります")
        for model in run.history.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)
    result, fresh = conduct(folder, records, settings, args.limit, runner)
    print(result["state"], result.get("stopped_at", ""), "新規", fresh)
    for key, data in result.get("groups", {}).items():
        print(key, "全項目一致", {n: data["summary"][n]["correct"] for n in STEPS},
              "資料外の断定", {n: data["summary"][n]["unsupported"] for n in STEPS})
    return int(result["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
