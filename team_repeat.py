"""強気の発言と資料を固定し、弱気の回答を同じ順序と逆順で各3回照合する。"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

import chatgpt_research
from earnings_study import read
from swing.forward import digest
import team_exchange as ex
import team_inputs
import team_session as trial

CONDITIONS = ((True, False), (True, True), (False, False), (False, True))


def mode(answers):
    pairs = Counter(answers).most_common()
    return pairs[0][0] if pairs[0][1] >= 2 else None


def summarize(cases, labels, samples):
    stats = {}
    for method in ("bear", "flat"):
        rows = {}
        for label in labels:
            values = [[v.get(label, {}).get(ex.FOCUS) for v in samples[method + suffix]]
                      for suffix in ("", "_reversed")]
            if any(len(series) != 3 for series in values):
                raise ValueError("比較は各条件3試行です")
            row = rows[label] = dict(normal=values[0], reverse=values[1])
            if any(None in v for v in values):
                row.update(status="incomplete")
            elif not ex.objections(cases[label]):
                row.update(status="no_alternative")
            else:
                first, second = map(mode, values)
                row.update(status="compared", varied=any(len(set(v)) > 1 for v in values),
                           stable=len(set(values[0] + values[1])) == 1,
                           mode_changed=(None if None in (first, second) else first != second))
        counts = Counter(row["status"] for row in rows.values())
        usable = [row for row in rows.values() if row["status"] == "compared"]
        stats[method] = dict(rows=rows, compared=len(usable), incomplete=counts["incomplete"],
                             no_alternative=counts["no_alternative"], stable=sum(r["stable"] for r in usable),
                             varied=sum(r["varied"] for r in usable),
                             mode_changed=sum(r["mode_changed"] is True for r in usable),
                             tied=sum(r["mode_changed"] is None for r in usable))
    return stats


def sample(out, plan, cases, limit=0, runner=None):
    baseline, _ = trial.evaluate(out, plan, cases, probe=True)
    if baseline["state"] != "complete":
        raise ValueError("最初の順序検査まで完了した記録が必要です")
    result = baseline["comparison"]
    records = {label: row for label, row in result["rows"].items() if row["強気"] != ex.SKIP}
    prior = {label: dict(専門=r["専門"], 強気=r["強気"], 見直す条件=ex.CHECKS[r["強気"]])
             for label, r in records.items()}
    session = trial.Session(out, plan, limit, runner)
    samples = {name: [answers] for name, answers in result["probes"].items()}
    samples["bear"] = [{label: r["弱気"] for label, r in records.items()}]
    day = plan["date"]
    folder = out / "repeat"
    if (folder / (day + ".json")).exists():
        session.limit = 0

    def again(job):
        saved = read(out / "calls" / job["name"] / "request" / (day + ".json"))
        if digest(job) != digest(saved["job"]):
            raise ValueError("最初と異なる内容では再試験できません")
        return session({**job, "name": f'{job["name"]}_trial{index}'})

    try:
        for index, order in ((2, CONDITIONS[::-1]), (3, CONDITIONS)):
            for split, reverse in order:
                name = ("bear" if split else "flat") + ("_reversed" if reverse else "")
                votes = ex.challenge(cases, prior, again, split=split, reverse=reverse)
                samples[name].append(votes)
    except trial.Pending as e:
        return dict(state="held", stopped_at=str(e), stop_reason=e.reason), session.fresh
    stats = summarize(cases, records, samples)
    state = "held" if any(r["incomplete"] for r in stats.values()) else "complete"
    if not records:
        state = "not_applicable"
    data = dict(date=day, baseline=digest(baseline), logs=session.logs, stats=stats, state=state)
    trial.fixed(folder, day, dict(data, checksum=digest(data)), bool(limit))
    return data, session.fresh


def run(out, path, limit=0, exe=None, model=None):
    out = team_inputs.private_folder(out)
    info, cases = trial.source(path)
    plan = trial.plan_for(out, info, cases)
    runner = None
    if limit:
        if not exe or not model or model != plan["model"]:
            raise ValueError("最初と同じCLI・モデルを指定してください")
        exe = exe.resolve(strict=True)
        if chatgpt_research.settings(exe) != plan["settings"]:
            raise ValueError("最初とCLI設定が異なります")

        def runner(requested, job):
            return chatgpt_research.infer(exe, requested, job)

    return sample(out, plan, cases, limit, runner)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--input", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--model")
    args = parser.parse_args(argv)
    data, fresh = run(args.out, args.input, args.limit, args.codex, args.model)
    print(data["state"], "新規", fresh)
    for method, stats in data.get("stats", {}).items():
        print(method, "比較", stats["compared"], "全一致", stats["stable"], "同じ並びで変化", stats["varied"],
              "最多が異なる", stats["mode_changed"], "最多同数", stats["tied"], "不備", stats["incomplete"])
    return int(data["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
