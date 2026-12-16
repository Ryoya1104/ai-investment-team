"""過去の初回試験の全日で、リスクと統括から見える議論を変える。価格の採点は読み込まない。"""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

import chatgpt_research
from earnings_study import read
from light_windows import root_dir
from swing.forward import digest
import team_exchange as ex
import team_history as history
import team_history_trial as trial
from team_inputs import private_folder
import team_risk_probe as risk


def evaluate(folder, source, settings=None, limit=0, runner=None):
    reports = trial.verified_results(folder, source)
    anchor = source["date"]
    prior = read(folder / "execution" / (anchor + ".json"))["settings"]
    if (type(limit) is not int or not 0 <= limit <= len(reports)*risk.LIMIT
            or limit and (runner is None or settings != prior)):
        raise ValueError("初回と同じ実行元、設定、対象日と残りの依頼上限を確認してください")
    fresh, checks = 0, {}
    for day, record in reports.items():
        if record["state"] != "complete":
            checks[day] = dict(state="not_applicable", reason=record["state"], rows={}, logs=[])
            continue
        session = folder / "risk-study" / anchor / day
        if fresh == limit and not (session / "visibility" / "protocol" / (day + ".json")).exists():
            break
        plan = dict(date=day, kind="historical-visibility", initial=digest(record), settings=prior)
        a, b = [dict(plan, model=model) for model in history.MODELS]
        cases = ex.public_cases(source["packets"][day]["rows"], include_flat=True)
        item, count = risk.conduct(session, a, b, cases, record, min(limit-fresh, risk.LIMIT), runner, history=True)
        checks[day] = item
        fresh += count
        if item["state"] == "held":
            break
    return checks, fresh


def combined(reports):
    return {day + "/" + topic: row for day, report in reports.items() if report["state"] == "complete"
            for topic, row in report["rows"].items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    args = parser.parse_args(argv)
    folder = private_folder(args.folder)
    data = history.freeze(root_dir(), folder, args.as_of.isoformat())
    settings = runner = None
    if args.limit:
        if not args.codex:
            parser.error("公式CLIを指定してください")
        exe = args.codex.resolve(strict=True)
        settings = chatgpt_research.settings(exe)
        for model in history.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    results, fresh = evaluate(folder, data, settings, args.limit, runner)
    print("新規", fresh)
    for d, record in results.items():
        print(d, record["state"], record.get("stopped_at", ""), len(record.get("rows", {})))
    if set(data["packets"]) != set(results) or any(r["state"] == "held" for r in results.values()):
        return 1
    rows = combined(results)
    print("対象", risk.counts(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
