"""議論の表示をリスクで、リスクの注目点の表示を統括で分けて点検する。"""
from __future__ import annotations

import json

from swing.forward import digest
import team_exchange as ex
import team_extension as extension
import team_peer
import team_synthesis as synthesis

ORDER = ("blind", "blind_reversed", "shown_reversed")
LIMIT = 2 * len(ORDER)
FIELDS = ("注目", "確認", "評価", "根拠")


def prepare(first):
    rows = first["rows"]
    debate = team_peer.prior_turns(dict(comparison=first))
    team = {}
    for k, row in rows.items():
        source = debate[k]
        for field in ("弱気", "再応答"):
            if row[field] is not None:
                source[field] = row[field]
        team[k] = dict(**source, リスク=row["リスク"])
    return debate, team


def request(cases, data, role, name, call):
    debate, team = data
    hidden = name.startswith("blind")
    reverse = name.endswith("_reversed")
    if role == "risk":
        material = {k: {} for k in cases} if hidden else debate
        answer = ex.risk_review(cases, material, call, reverse=reverse)
        return answer if set(answer) == set(cases) else None
    if hidden:
        team = {k: dict(row, リスク=dict(確認=row["リスク"]["確認"])) for k, row in team.items()}
    result = ex.appraisal(cases, call, team, reverse=reverse)
    return result if result["priority"] is not None else None


def original(cases, data, first, logs, actors):
    records = {}
    for role, title in (("risk", "リスク"), ("lead", "統括")):
        log, = [entry for entry in logs if entry["name"] == role]
        items = {k: row[title] for k, row in first["rows"].items()}
        if role == "lead":
            items["優先"] = first["lead"]

        def replay(job):
            if digest(job) != log["request"] or log.get("actor", "original") != actors[role]:
                raise ValueError("初回の依頼または担当が異なります")
            return json.dumps(items)

        item = request(cases, data, role, "shown", replay)
        if item is None:
            raise ValueError("初回の回答が不足しています")
        records[role] = {"shown": item}
    return records


def assess(cases, first, answers):
    rows = {}
    for k, case in cases.items():
        focus = (first["rows"][k]["弱気"] or {}).get(ex.FOCUS, ex.SKIP)
        row = rows[k] = dict(focus=focus, constrained=case["gate"] != "passed")
        for field in FIELDS:
            role = "risk" if field in ("注目", "確認") else "lead"
            trials = answers[role]
            values = []
            for name in ("blind", "blind_reversed", "shown", "shown_reversed"):
                data = trials[name] if role == "risk" else trials[name]["rows"]
                values.append(data[k][field])
            row[field] = dict(values=values, **synthesis.changes(values))
        attention = row["注目"]
        row["to_focus"] = (focus != ex.SKIP and attention["stable_difference"]
                           and attention["values"][2] == focus)
    return rows


def counts(rows):
    data = list(rows.values())
    focused = [row for row in data if row["focus"] != ex.SKIP]
    counts_by_field = {}
    for field in FIELDS:
        varied = sum(r[field]["varied_before"] or r[field]["varied_after"] for r in data)
        changed = sum(r[field]["stable_difference"] for r in data)
        counts_by_field[field] = dict(varied=varied, changed=changed, same=len(data)-varied-changed)
    return dict(total=len(data), forced=sum(r["constrained"] for r in data), focus=len(focused),
                to_focus=sum(r["to_focus"] for r in focused), fields=counts_by_field)


def conduct(out, plan, peer, cases, baseline, limit=0, runner=None, *, history=False):
    if type(limit) is not int or not 0 <= limit <= LIMIT:
        raise ValueError("この試験の上限は6回です")
    if baseline["state"] != "complete":
        raise ValueError("初回の議論が完了していません")
    first = baseline["initial" if history else "comparison"]
    if not first["complete"] or set(first["rows"]) != set(cases) or not cases:
        raise ValueError("初回の対象が異なります")
    actors = dict(risk="peer" if history else "original", lead="original")
    material = prepare(first)
    records = original(cases, material, first, baseline["logs"], actors)
    spec = dict(date=plan["date"], version=1, source=digest(baseline), cases=digest(cases), actors=actors,
                models=[plan["model"], peer["model"]], order=list(ORDER), changes_priority=False)

    def experiment(call):
        for name in ORDER:
            for role, actor in actors.items():
                job_name = role + "_" + name

                def ask(job):
                    return call(actor, dict(job, name=job_name))

                result = request(cases, material, role, name, ask)
                if result is None:
                    return dict(state="held", stopped_at=job_name)
                records[role][name] = result
        priorities = {name: t["priority"] for name, t in records["lead"].items()}
        return dict(state="complete", rows=assess(cases, first, records), priorities=priorities)

    return extension.paired(out, plan, peer, "visibility", spec, experiment, limit, runner)


def main(argv=None):
    args = extension.arguments(__doc__, argv)
    plan, cases, first, _ = extension.baseline(args.out, args.input)
    runner = extension.executor(args, plan)
    result, fresh = conduct(args.out, plan, plan, cases, first, args.limit, runner)
    print("リスクと統括", result["state"], "初回2件を参照　新規", fresh, result.get("stopped_at", ""))
    if result["state"] == "complete":
        print(counts(result["rows"]))
    print("初回の評価・優先を維持。発注なし")
    return int(result["state"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
