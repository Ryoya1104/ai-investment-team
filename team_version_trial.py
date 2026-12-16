"""固定済みの旧版と同じ観測で第4版の各担当を試す。評価・登録は更新しない。"""
from __future__ import annotations

import argparse
from pathlib import Path

from light_windows import root_dir
from swing.forward import digest
import team_exchange as ex
import team_extension
import team_inputs
import team_notes
import team_session


def verify(before, after):
    def original(data):
        item = data.copy()
        item.pop("version")
        item["report"] = {k: v for k, v in item["report"].items() if k != "filing_notes"}
        return item

    if before["version"] >= 4 or after["version"] != 4 or digest(original(before)) != digest(original(after)):
        raise ValueError("照合時刻・観測・仮条件が同じ旧版と第4版を指定してください")


def study(out, plan, first, info, cases, limit=0, runner=None):
    if type(limit) is not int or not 0 <= limit <= 14 or first["state"] != "complete":
        raise ValueError("初回の完了と上限を確認してください")
    spec = dict(version=4, revised=info, cases=digest(cases), changes_priority=False)
    known = {(row["name"], row["request"]) for row in first["logs"]}
    previous = team_session.Session(out, plan, 0, None)

    def experiment(call):
        def ask(job):
            if (job["name"], digest(job)) in known:
                try:
                    return previous(job)
                except team_session.Pending as exc:
                    raise ValueError("一致した質問の初回回答がありません") from exc
            return call(job)

        result = ex.review(cases, ask, probe=True)
        stats = ex.stability(cases, result)
        complete = result["complete"] and not any(s["incomplete"] for s in stats.values())
        return dict(state="complete" if complete else "held", reused=previous.logs,
                    comparison=result, stability=stats)

    return team_extension.conduct(out, plan, first, "version_4", spec, experiment, limit, runner)


def prepare(out, path, revised):
    before, after = team_inputs.load(path), team_inputs.load(revised)
    verify(before, after)
    plan, _, first, _ = team_extension.baseline(out, path)
    info, cases = team_session.source(revised)
    if plan["source_sha256"] != digest(before) or info["source_sha256"] != digest(after):
        raise ValueError("照合中に入力が変化しました")
    team_notes.restore(root_dir(), after["report"])
    return plan, first, info, cases


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "revised", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--model")
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, choices=range(15), required=True)
    args = parser.parse_args(argv)
    if args.limit and not (args.model and args.codex):
        parser.error("初回のCLIとモデルを指定してください")
    out = team_inputs.private_folder(args.out)
    plan, first, info, cases = prepare(out, args.input, args.revised)
    result, n = study(out, plan, first, info, cases, args.limit, team_extension.executor(args, plan))
    print("第4版", result["state"], "新規", n, "件", result.get("stopped_at", ""))
    if result["state"] == "complete":
        print("同じ質問を再利用", len(result["reused"]), "件。元の評価と登録は変更なし")
        for k, row in result["comparison"]["rows"].items():
            original = first["comparison"]["rows"][k]
            print(k, "変化した担当", [key for key in row if row[key] != original[key]])
    return int(result["state"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
