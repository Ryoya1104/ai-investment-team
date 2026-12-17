"""登録後の相互質問を、一回分の明示上限で照合・再生・継続する。定期実行・注文なし。"""
from __future__ import annotations

import argparse
from pathlib import Path

from swing.forward import digest
import team_context_questions as context
import team_first_reply as first
import team_preopen_run as preopen
import team_question_changes as changes
import team_question_limits as limits
import team_reply_context as evidence
import team_reply_questions as questions
import team_session as session
import team_support_check as support

STEPS = ((questions, questions.LIMIT), (context, questions.LIMIT), (limits, limits.LIMIT))
LIMIT = sum(cap for _, cap in STEPS)
NAMES = {questions.NAME: "相互質問", context.NAME: "当日の動きの補足",
         limits.NAME: "片方の観測だけを確認", changes.NAME: "両役に二つの変化を確認"}
STATES = {"ready": "未完了", "held": "記録の確認が必要・再送なし", "complete": "完了"}


def validate(root, day, rows):
    """途中の準備や試行の一部だけがなくなっていたら、新しい依頼に進まない。"""
    path = day+".json"
    records = [(root/k/path).is_file() for k in ("support-check", "first-reply", "reply-context")]
    exists = any(r["exists"] for r in rows)
    if (not records[0] and any(records[1:]) or exists and not all(records[:2])
            or any(row["exists"] for row in rows[1:]) and not records[2]):
        raise ValueError("以前の比較の保存記録が不足しています")
    return records


def inventory(root, day, steps=STEPS):
    other = limits if steps[-1][0] is changes else changes
    if (root/day/other.NAME).exists():
        raise ValueError("最後の検査の種類が保存済みの記録と異なります")
    rows = []
    for module, cap in steps:
        group = root/day/module.NAME
        protocol = (group/"protocol"/(day+".json")).is_file()
        starts = set(group.glob("*/calls/*/started"))
        replies = set(group.glob("*/calls/*/*.json"))
        complete = (group/"result"/(day+".json")).is_file()
        stages = module.STAGES if module in (limits, changes) else questions.STAGES
        order = [group/actor/"calls"/s/"started" for s in stages for actor in questions.ACTORS]
        if (group.exists() and not protocol or len(starts) > cap or len(replies) > len(starts)
                or set(order[:len(starts)]) != starts
                or any(p.name != day+".json" or p.parent/"started" not in starts for p in replies)
                or complete and len(starts) != len(replies)):
            raise ValueError("対象外または一部だけの試行記録があります")
        rows.append(dict(step=module.NAME, exists=protocol, started=len(starts), saved=complete))
    return rows


def run(args, limit, *, connect=None, notice=None):
    if type(limit) is not int or not 0 <= limit <= LIMIT or not args.input or args.revised and not args.supplement:
        raise ValueError("実測の入力、版と新規の合計上限を確認してください")
    if getattr(args, "financial_context", False) and not getattr(args, "conditions", False):
        raise ValueError("決算の補足には二つの仮定の検査を指定してください")
    root, settings, packets, _, proof = support.inspect(args)
    day = proof["date"]
    if set(packets) != {day} or proof["mode"] not in ("live", "supplement"):
        raise ValueError("登録済みの1日だけが対象です")
    steps = (*STEPS[:-1], (changes, changes.LIMIT)) if getattr(args, "conditions", False) else STEPS
    initial = inventory(root, day, steps)
    saved = validate(root, day, initial)
    start = sum(k["started"] for k in initial)
    new, runner = 0, None
    results = {}
    base = dict(date=day, mode=proof["mode"], source=packets[day][0]["source"],
                models=list(preopen.MODELS), orders=False, changes_priority=False)

    def status(state, step):
        logs = inventory(root, day, steps)
        if sum(k["started"] for k in logs) != start + new:
            raise ValueError("試行記録と今回の新規依頼数が一致しません")
        return dict(base, state=state, step=step, started={r["step"]: r["started"] for r in logs},
                    results=results, fresh=new, limit=limit)

    if not limit and not all(saved):
        return status("ready", "prepare")
    session.fixed(root/"support-check", day, proof, bool(limit))
    folder, _, _, _, record = first.examine(args)
    if folder != root or record["date"] != day or record["original"] != digest(proof):
        raise ValueError("元の検査が異なります")
    session.fixed(root/"first-reply", day, record, bool(limit))
    folder, prices = evidence.examine(args)
    if folder != root or prices["date"] != day or prices["source"] != digest(proof):
        raise ValueError("元の当日の資料が異なります")
    session.fixed(root/"reply-context", day, prices, bool(limit))

    for index, (module, cap) in enumerate(steps):
        if module is questions:
            original = bundle = questions.prepare(args)
        elif module is context:
            extended = bundle = context.prepare(args, prior=original)
        else:
            bundle = module.prepare(args, prior=original, supplement=extended)
        folder, config, tasks, reference = bundle[:4]
        spec, subjects = tasks[day]
        if (folder != root or settings != config or spec["source"] != base["source"]
                or spec["models"] != base["models"] or digest(reference) != digest(record)
                or spec["mode"] != base["mode"] or spec["date"] != day):
            raise ValueError("対象会社・試行設定・元の資料が一致しません")
        entry = initial[index]
        step = module.NAME
        if not subjects:
            if entry["exists"]:
                raise ValueError("対象がないのに試行が記録されています")
            results[step] = dict(state="not_applicable", companies=0, requests=0)
            continue
        if not entry["saved"] and any(r["exists"] for r in initial[index+1:]):
            raise ValueError("後の検査が始まっているのに先の回答が未確定です")
        allowance = 0 if entry["saved"] else min(limit-new, cap)
        if not allowance and not entry["exists"]:
            return status("ready", step)
        if allowance and runner is None:
            if connect is None:
                raise ValueError("新規の検査には公式CLIが必要です")
            options, runner = connect()
            if options != settings or not callable(runner):
                raise ValueError("当初と現在の実行設定が異なります")
        if notice:
            notice(step, len(subjects), new, allowance)
        output, used, *_ = module.conduct(bundle, allowance, runner if allowance else None)
        if not 0 <= used <= allowance or used+entry["started"] > cap:
            raise ValueError("上限を超えた依頼があります")
        new += used
        if output["state"] != "complete":
            reason = output.get("stop_reason")
            return status("ready" if reason == "limit" else "held", step)
        if len(output["logs"]) != cap or used+entry["started"] != cap:
            raise ValueError("対応する依頼の一部がありません")
        results[step] = dict(state="complete", companies=len(subjects), requests=cap,
                             finished=output["logs"][-1]["finished"], counts=output["counts"])
    return status("complete", "done")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    support.options(parser)
    parser.add_argument("--limit", required=True, type=int)
    parser.add_argument("--conditions", action="store_true", help="最後の8回を全対象の二つの変化の検査に使う")
    parser.add_argument("--financial-context", action="store_true", help="二つの仮定で決算の読み取りも検査する")
    parser.add_argument("--codex", type=Path)
    args = parser.parse_args(argv)
    support.check(parser, args)
    if args.financial_context and not args.conditions:
        parser.error("--financial-context は --conditions と併用します")
    if not args.input or not 0 <= args.limit <= LIMIT or args.limit and not args.codex:
        parser.error(f"実測と上限0〜{LIMIT}を指定。新規の場合は公式CLIが必要です")

    def notice(step, companies, used, allowed):
        print(NAMES[step], companies, "社　ここまでの新規", used, "この段階の上限", allowed, flush=True)

    result = run(args, args.limit, connect=lambda: preopen.session(args.codex), notice=notice)
    print(result["date"], result["mode"], STATES[result["state"]], result["step"], flush=True)
    print("指定モデル", *result["models"], "試行開始済み", result["started"])
    print("新規依頼", result["fresh"], "上限", args.limit, "検査のみ。優先の変更・注文なし")
    return int(result["state"] == "held" or args.limit and result["state"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
