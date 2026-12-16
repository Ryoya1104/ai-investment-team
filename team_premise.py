"""当初の強気の根拠と後日の同じ比較、各論点が選ばれた回数を区別する。"""
from __future__ import annotations

from collections import Counter

import team_lead_review as lead
from team_rebuttal import observation

STATUS = dict(stands="同じ条件が成立", middle="同水準", changed="逆の方向", missing="直接資料なし")
FOCUS = dict(faded="議論後に優先から外れた", kept="議論の前後で重視", new="議論後に初めて重視",
             other="前後とも最優先に挙がらず")


def premise(company, row):
    key = company["key"]
    material = row["material"]
    if (key not in lead.ex.PRIMARY or company["claim"] != observation(key, 1)
            or company["claim"] != material["当初の強気の根拠"]):
        raise ValueError("当初の強気の根拠が異なります")
    kinds = {observation(key, v): state for v, state in ((-1, "changed"), (0, "middle"), (1, "stands"))}
    direct = [v for v in material["今回の資料"].values() if v in kinds]
    if len(direct) > 1:
        raise ValueError("同じ根拠の資料が重複または矛盾しています")
    return dict(key=key, current=direct[0] if direct else None, state=kinds[direct[0]] if direct else "missing")


def sequence(issue):
    before, after = issue["before"], issue["after"]
    if type(before) is not bool or type(after) is not bool or issue["faded"] != (before and not after):
        raise ValueError("議論で重視した論点の記録が異なります")
    if before:
        return "kept" if after else "faded"
    return "new" if after else "other"


def one(company, row, answers):
    if set(company["issues"]) != set(row["expected"]):
        raise ValueError("統括の論点と当初の懸念が異なります")
    result = premise(company, row)
    pairs = [(a, b) for a in lead.ACTORS for b in lead.ORDERS]
    votes, choices = {}, {}
    for mode in lead.MODES:
        batch = [answers[a][b][mode] for a, b in pairs]
        support = Counter(v["仮説"] for v in batch)
        focus = Counter(v["次に重視"] for v in batch)
        if (not support.keys() <= set(lead.STANCES) or
                not focus.keys() <= (set(company["issues"]) | {lead.ex.SKIP})):
            raise ValueError("仮説または次の確認先が不正です")
        votes[mode] = dict(support)
        choices[mode] = dict(focus)
    issues = {}
    for k, issue in company["issues"].items():
        issues[k] = dict(sequence=sequence(issue), status=issue["status"],
                         selected={mode: x.get(k, 0) for mode, x in choices.items()})
    revisions = {}
    for field in lead.FIELDS[:2]:
        totals = Counter()
        for a, b in pairs:
            values = {mode: answers[a][b][mode][field] for mode in lead.MODES}
            stable = values["discussion"] == values["repeat"]
            # 同文の2回で答えが異なる場合を資料番号の効果に含めない。
            if not stable:
                totals["unstable"] += 1
            elif values["discussion"] == values["checked"]:
                totals["same"] += 1
            else:
                totals["shifted"] += 1
        revisions[field] = dict(totals)
    return dict(result, votes=votes, choices=choices, issues=issues, revisions=revisions)


def analyze(packets, reports, records):
    by_day = {}
    states = {s: Counter() for s in STATUS}
    selected = {s: Counter() for s in FOCUS}
    changes = {f: Counter() for f in lead.FIELDS[:2]}
    for day, (_, rows) in packets.items():
        out = by_day[day] = {}
        turns = reports[day]["turns"]
        for label, row in rows.items():
            answers = {a: {b: {mode: turns[a][b][mode][label] for mode in lead.MODES}
                           for b in lead.ORDERS} for a in lead.ACTORS}
            case = out[label] = one(records[day]["rows"][label], row, answers)
            state = states[case["state"]]
            state["cases"] += 1
            state.update(case["votes"]["checked"])
            if len(case["votes"]["checked"]) > 1:
                state["different"] += 1
            for info in case["issues"].values():
                group = selected[info["sequence"]]
                group["issues"] += 1
                group["revisited"] += info["selected"]["checked"] > 0
                group["pending"] += info["status"] == "pending"
                group.update(info["selected"])
            for field, counts in case["revisions"].items():
                changes[field].update(counts)
    return dict(by_day=by_day, states=states, selected=selected, changes=changes)
