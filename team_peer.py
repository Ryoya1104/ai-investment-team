"""別のモデルに同じ単独評価と反証を依頼する研究比較。初回の判断は維持する。"""
from __future__ import annotations

from earnings_study import read
from swing.forward import digest
import team_cross
import team_exchange as ex
import team_extension


def prior_turns(first):
    return {label: dict(専門=row["専門"], 強気=row["強気"], 見直す条件=ex.CHECKS.get(row["強気"], ex.SKIP))
            for label, row in first["comparison"]["rows"].items()}


def locked_call(out, day, call):
    def checked(job):
        folder = out / "cross" if job["name"] in ("first", "reverse", "again") else out
        path = folder / "calls" / job["name"] / "request" / (day + ".json")
        original = read(path)
        if digest(original["job"]) != digest(job):
            raise ValueError("モデル以外の依頼内容が変わりました")
        return call(job)
    return checked


def differences(first, cross, single, focused, flipped, grades):
    initial = first["comparison"]
    labels = {k for k, row in initial["rows"].items() if row["強気"] != ex.SKIP}
    if (single["priority"] is None or set(single["rows"]) != set(initial["rows"])
            or set(focused) != labels or set(flipped) != labels
            or any(set(v) != set(cross["rows"]) for v in grades)):
        return None
    summary = {"evaluation": [], "single_basis": [], "primary": [], "peer_order": [],
               "grade_changes": [], "original_varied": [], "peer_varied": [], "both_stable_different": []}
    for label, row in initial["rows"].items():
        if single["rows"][label]["評価"] != row["単独"]["評価"]:
            summary["evaluation"].append(label)
        if single["rows"][label]["根拠"] != row["単独"]["根拠"]:
            summary["single_basis"].append(label)
        if label in labels:
            if row["弱気"][ex.FOCUS] != focused[label][ex.FOCUS]:
                summary["primary"].append(label)
            if focused[label][ex.FOCUS] != flipped[label][ex.FOCUS]:
                summary["peer_order"].append(label)
    for label, row in cross["rows"].items():
        for key, item in row["issues"].items():
            ref, other = item["grades"], [g[label][key] for g in grades]
            topic = f"{label}/{key}"
            if ref[0] != other[0]:
                summary["grade_changes"].append(topic)
                if len(set(ref)) == len(set(other)) == 1:
                    summary["both_stable_different"].append(topic)
            if len(set(ref)) > 1:
                summary["original_varied"].append(topic)
            if len(set(other)) > 1:
                summary["peer_varied"].append(topic)
    return dict(summary, same_priority=single["priority"] == initial["single"], candidates=len(labels),
                topics=sum(len(row["issues"]) for row in cross["rows"].values()))


def compare(cases, first, cross, targets, call):
    single = ex.appraisal(cases, call)
    prior = prior_turns(first)
    normal = ex.challenge(cases, prior, call)
    flipped = ex.challenge(cases, prior, call, reverse=True)
    grades = [team_cross.grade(targets, call, "first"), team_cross.grade(targets, call, "reverse", True),
              team_cross.grade(targets, call, "again")]
    changes = differences(first, cross, single, normal, flipped, grades)
    return dict(state="complete" if changes is not None else "held", single=single, bear=normal,
                flipped=flipped, grades=grades, changes=changes)


def alternate(plan, name):
    if not name or name == plan["model"]:
        raise ValueError("比較には初回と異なるモデルを指定してください")
    return dict(plan, model=name)


def evaluate(out, plan, cases, first, notes, name, limit=0, runner=None):
    new = alternate(plan, name)
    original, _ = team_cross.evaluate(out, plan, cases, first, notes)
    if original["state"] not in ("complete", "not_applicable"):
        raise ValueError("初回の論点別検討が未完了です")
    targets = team_cross.targets(cases, first, notes)
    spec = dict(version=1, original=plan["model"], initial_issues=digest(original), grade_trials=3,
                changes_priority=False)

    def run(session):
        return compare(cases, first, original, targets, locked_call(out, plan["date"], session))

    return team_extension.conduct(out, new, first, "peer", spec, run, limit, runner)


def main(argv=None):
    args = team_extension.arguments(__doc__, argv)
    plan, cases, first, notes = team_extension.baseline(args.out, args.input)
    runner = team_extension.executor(args, alternate(plan, args.model))
    result, fresh = evaluate(args.out, plan, cases, first, notes, args.model, args.limit, runner)
    print(result["state"], "新規", fresh)
    if result.get("changes") is not None:
        print("単独の優先", result["single"]["priority"])
        for k, values in result["changes"].items():
            print(k, len(values) if isinstance(values, list) else values)
    return int(result["state"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
