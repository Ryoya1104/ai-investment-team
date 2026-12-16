"""全ての懸念を自動で残すと伝えたとき、留保が選択へ変わるかを同じ議論で検査する。"""
from __future__ import annotations

from collections import Counter

from earnings_study import read
from swing.forward import digest
import team_focus_trial as trial

ORIGINAL = "独立して点検したい弱点は「重視する懸念」に残す。"
OPTIONAL = ("全ての懸念は選択にかかわらず自動で残る。記録のために「重視する懸念」を無理に選ばない。"
            "有力な懸念がない場合や、どれを重視すべきか判断できない場合は留保してよい。")
LIMIT = len(trial.ACTORS)*len(trial.ORDERS)
CAUTION = "重視する懸念"
MODES = (*trial.MODES, "optional")


def request(data, order):
    job = trial.request(data, order, "separate")
    if job["prompt"].count(ORIGINAL) != 1:
        raise ValueError("既存の指示を置換できません")
    return dict(job, name="optional_"+order, prompt=job["prompt"].replace(ORIGINAL, OPTIONAL))


def change(before, again, answer, field):
    hold = "判断保留" if field == "仮説" else trial.ex.SKIP
    if before != again:
        return "unstable"
    if before == hold:
        return "stayed_held" if answer == hold else "selected"
    return "kept" if answer == before else "dropped" if answer == hold else "other"


def inspect(topics, turns):
    original = trial.analyze(topics, turns, modes=MODES)
    rows = {}
    for label in topics:
        readings = original[label]
        shifts = {}
        for mode in ("separate", "optional"):
            stats = shifts[mode] = {}
            for field in trial.FIELDS:
                values = []
                for actor in trial.ACTORS:
                    for order in trial.ORDERS:
                        first, repeat, latest = [turns[k][actor][order][label][field]
                                                 for k in ("original", "repeat", mode)]
                        values.append(change(first, repeat, latest, field))
                stats[field] = values
        rows[label] = dict(readings=readings, changes=shifts)
    return rows


def summarize(rows):
    conditions, paired = {}, Counter()
    for mode in MODES:
        fields, changes = {}, {}
        for field in trial.FIELDS:
            stats = Counter()
            for row in rows:
                stats.update({k: int(v) for k, v in row["readings"][mode]["metrics"][field].items()})
            fields[field] = dict(stats)
            if mode in ("separate", "optional"):
                changes[field] = dict(Counter(v for r in rows for v in r["changes"][mode][field]))
        conditions[mode] = dict(fields=fields, changes=changes)
    for row in rows:
        first = row["changes"]["separate"][CAUTION]
        second = row["changes"]["optional"][CAUTION]
        for a, b in zip(first, second, strict=True):
            if a in ("selected", "stayed_held"):
                paired[a+"_"+b] += 1
    return dict(companies=len(rows), conditions=conditions, held_pairs=dict(paired))


def study(data, call):
    answers = {}
    for i, actor in enumerate(trial.ACTORS):
        by_order = answers[actor] = {}
        for order in trial.ORDERS[::1 if not i else -1]:
            job = request(data, order)
            values = trial.ex.parsed(job, call(actor, job))
            if set(values) != set(data["topics"]):
                return dict(state="held", stopped_at=actor+"/"+job["name"])
            by_order[order] = values
    rows = inspect(data["topics"], dict(data["earlier"], optional=answers))
    return dict(state="complete", answers=answers, rows=rows, totals=summarize(list(rows.values())))


def inputs(args):
    root, packets, settings, source = trial.inputs(args)
    earlier, count = trial.conduct(root, packets, settings)
    if count or set(earlier) != set(packets):
        raise ValueError("元の3条件の全日分の照合が必要です")
    prepared = {}
    for d, (plan, data) in packets.items():
        prior = earlier[d]
        if data:
            if prior["state"] != "complete" or prior["turns"]["original"] != data["initial"]:
                raise ValueError("同じ議論の回答の完了が必要です")
            stored = read(root / d / "focus" / "result" / (d+".json"))
            if stored != dict(prior, checksum=digest(prior)):
                raise ValueError("元の留保の集計と一致しません")
        elif prior["state"] != "not_applicable":
            raise ValueError("議論対象のない日は比較できません")
        subject = dict(data, earlier=prior["turns"]) if data else {}
        spec = dict(date=d, version=1, original=digest(plan), subjects=digest(subject), prior=digest(prior),
                    instructions=digest(OPTIONAL), models=list(trial.team_history.MODELS), initial=plan["initial"],
                    priority=False, orders=False)
        prepared[d] = spec, subject
    return root, prepared, settings, source


def conduct(root, packets, settings, limit=0, runner=None, through=None, progress=None):
    return trial.run(root, packets, settings, limit, runner, through, progress, name="optional",
                     instructions=OPTIONAL, per_day=LIMIT, experiment=study)


def verify(folder, packets, settings, source):
    results, n = conduct(folder, packets, settings)
    if n or set(results) != set(packets) or set(packets) != set(source["packets"]):
        raise ValueError("期間内の追加記録が不足しています")
    for day, (plan, data) in packets.items():
        result = results[day]
        if not data and result["state"] == "not_applicable":
            continue
        if not data or result["state"] != "complete":
            raise ValueError("未完了の比較は表示できません")
        saved = read(folder / day / "optional" / "result" / (day+".json"))
        if (saved != dict(result, checksum=digest(result)) or saved["protocol"] != digest(plan)
                or len(saved["logs"]) != LIMIT):
            raise ValueError("保存した比較と異なります")
        if not result["rows"].keys() <= source["packets"][day]["rows"].keys():
            raise ValueError("当初の会社と異なります")
    return results


def main(argv=None):
    return trial.execute(argv, __doc__, inputs, conduct, LIMIT, summarize)


if __name__ == "__main__":
    raise SystemExit(main())
