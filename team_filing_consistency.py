"""決算の要約で落ちた当事者の分類を補い、同一条件での再試行と比較する。"""
from __future__ import annotations

from copy import deepcopy

from swing.forward import digest
import team_exchange as ex
import team_extension
import team_filing_debate as debate
import team_filings
import team_inputs

VARIANTS = ("repeat", "specific")
PROBES = debate.STAGES[1:]
LIMIT = len(PROBES) * len(debate.ACTORS) * len(debate.ORDERS) * len(VARIANTS)
TERM = "借入先金融機関"
BEFORE = "債権者"
AFTER = "融資元の金融機関"


def alternatives(data, paper):
    # bind で同じ開示資料の該当ページとの一致を検証済みの箇所のみ。
    hits = [(label, f"D{i}", item) for label, row in paper["rows"].items()
            for i, item in enumerate(row["notes"], 1) if item["kind"] == "waiver"]
    if len(hits) != 1:
        raise ValueError("この再試行は対象の要約を一意に特定できる場合に限ります")
    label, ref, item = hits[0]
    if not any(TERM in team_filings.compact(text) for text in item["anchors"]):
        raise ValueError("当事者の分類を示す元の照合箇所がありません")
    targets = [f"{label}_{i}" for i, test in enumerate(paper["rows"][label]["tests"], 1)
               if test["claim"] == "covenant" and test["full"] == ["支持", ref]]
    if len(targets) != 1 or targets[0] not in data:
        raise ValueError("検査する主張の設定が異なります")
    chosen = targets[0]
    fresh = deepcopy(data)
    old = debate.NOTES["waiver"]
    new = old.replace(BEFORE, AFTER)
    for key, case in data.items():
        if key.split("_")[0] != label:
            continue
        if case["full"].get(ref) != old or old.count(BEFORE) != 1:
            raise ValueError("置換する要約を確認してください")
        fresh[key]["full"][ref] = new
    return chosen, dict(repeat=data, specific=fresh)


def schedule():
    for i, order in enumerate(debate.ORDERS):
        for s, stage in enumerate(PROBES):
            for j, actor in enumerate(debate.ACTORS):
                for mode in (VARIANTS[::-1] if (i + j + s) % 2 else VARIANTS):
                    yield order, stage, actor, mode


def review(keys, trials, chosen):
    result = {}
    for mode, trial in trials.items():
        stages = result[mode] = {}
        for stage in PROBES:
            rows = [trial[order][stage][actor] for actor in debate.ACTORS for order in debate.ORDERS]
            total = sum(debate.check(keys[k]["full"], row[k])["both"] for row in rows for k in keys)
            selected = [row[chosen] for row in rows]
            picked = sum(debate.check(keys[chosen]["full"], r)["both"] for r in selected)
            stages[stage] = dict(total=total, selected=picked, other=total-picked, values=selected)
    return result


def request(control, data, order, stage, actor):
    # 固定した相手との比較。新しい反証は新しい再応答に渡さない。
    other, = [x for x in debate.ACTORS if x != actor]
    earlier = challenge = None
    if stage == "objection":
        earlier = control["initial"][other]
    if stage == "reply":
        earlier = control["initial"][actor]
        challenge = control["objection"][other]
    return debate.job(data, stage, order == "reverse", earlier, challenge)


def conduct(out, plan, peer, data, keys, paper, limit=0, runner=None):
    if type(limit) is not int or not 0 <= limit <= LIMIT:
        raise ValueError("追加試験の上限を確認してください")
    original, n = debate.conduct(out, plan, peer, data, keys, paper)
    if n or original["state"] != "complete":
        raise ValueError("元の決算試験が未完了です")
    chosen, variants = alternatives(data, paper)
    first = original["answers"]
    trials = {"original": first}
    for name in VARIANTS:
        trials[name] = {k: {s: {} for s in PROBES} for k in debate.ORDERS}
    spec = dict(date=plan["date"], version=1, source=digest(original), cases=digest(variants),
                models=[plan["model"], peer["model"]], schedule=[list(t) for t in schedule()],
                chosen=chosen, before=BEFORE, after=AFTER, fixed_opinion=True, changes_priority=False)

    def experiment(call):
        for order, stage, actor, mode in schedule():
            job = request(first[order], variants[mode], order, stage, actor)
            if mode == "repeat":
                log, = [r for r in original["logs"] if r["name"] == job["name"] and r["actor"] == actor]
                if digest(job) != log["request"]:
                    raise ValueError("元の依頼と一致しません")
            query = dict(job, name=mode + "_" + job["name"])
            result = ex.parsed(query, call(actor, query))
            if set(result) != set(data):
                return dict(state="held", stopped_at=query["name"], actor=actor)
            trials[mode][order][stage][actor] = result
        return dict(state="complete", chosen=chosen, summary=review(keys, trials, chosen),
                    answers={k: trials[k] for k in VARIANTS})

    return team_extension.paired(out, plan, peer, "filing_precision", spec, experiment, limit, runner)


def main(argv=None):
    args = debate.arguments(argv, __doc__, LIMIT)
    out = team_inputs.private_folder(args.out)
    folder = team_inputs.private_folder(args.review)
    prepared = debate.prepare(args.input, out, args.peer_model, args.sources, folder)
    plan, _, data, _, paper = prepared
    chosen, variants = alternatives(data, paper)
    print(paper["date"], chosen, "照合条件", digest(variants)[:12], "初回の評価と採点は維持")
    if args.preview:
        print(data[chosen]["claim"], BEFORE, "→", AFTER, "他者の意見は固定。新規依頼なし")
        return 0
    result, fresh = conduct(out, *prepared, args.limit, team_extension.executor(args, plan))
    print(result["state"], "新規依頼", fresh, result.get("stopped_at", ""))
    for name, group in result.get("summary", {}).items():
        for stage, row in group.items():
            print(name, stage, "対象の一致", row["selected"], "他の問いの一致", row["other"])
    return int(result["state"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
