"""月初の過去検査で対話を再生・保存する。価格の採点は別の手順。"""
from __future__ import annotations

import argparse
from datetime import date, datetime
from pathlib import Path

import chatgpt_research
from earnings_study import read
from swing.forward import JST, digest
import team_history as history
import team_history_trial as trial
from team_inputs import private_folder
import team_monthly as monthly
from team_session import fixed


def earlier(source, prior):
    if not source["overlap"]:
        return {}, None
    if prior is None:
        raise ValueError("過去の重複日を検証できません")
    original = read(prior)
    if original.get("checksum") != digest({k: v for k, v in original.items() if k != "checksum"}):
        raise ValueError("前の試験の照合に失敗しました")
    folder = prior.parent.parent
    reports = trial.verified_results(folder, original, guarded=True)
    config = read(folder / "guarded" / "execution" / (original["date"] + ".json"))
    if sorted(set(reports) & set(source["packets"])) != source["overlap"]:
        raise ValueError("重複日が一致しません")
    selected = {}
    for d in source["overlap"]:
        if original["packets"][d] != source["packets"][d]:
            raise ValueError("前の試験と月初の入力が異なります")
        selected[d] = reports[d]
    return selected, config["settings"]


def load(folder, start, end, prior):
    if end >= datetime.now(JST).date():
        raise ValueError("前営業日までの資料を指定してください")
    spec = monthly.plan(folder, start, end, prior)
    source = monthly.freeze(folder, spec)
    old, config = earlier(source, prior)
    return source, old, config


def conduct(folder, inputs, settings=None, limit=0, runner=None, *, through=None, seal=False, progress=None):
    return run(folder, inputs, settings, limit, runner, through, seal, progress,
               daily_limit=history.MAX_REQUESTS, run_day=trial.day_trial)


def run(folder, inputs, settings, limit, runner, through, seal, progress, *, daily_limit, run_day):
    source, past, required = inputs
    day = source["date"]
    stages = sorted(source["packets"])
    if through is not None and through not in stages:
        raise ValueError("対象の月初日を指定してください")
    if (sorted(past) != source["overlap"] or not source["settings"]["rebound_guard"]
            or not all(source["packets"][d]["date"] == d for d in stages)):
        raise ValueError("日付と検査条件を照合できません")
    if type(limit) is not int or not 0 <= limit <= (len(stages)-len(past))*daily_limit:
        raise ValueError("新規依頼の上限が不正です")
    path = folder / "execution" / (day + ".json")
    sealed = (folder / "sealed" / path.name).exists()
    if (seal and (limit or through)) or (sealed and (limit or through)):
        raise ValueError("全日、上限0で確定・再生してください")
    if limit and (runner is None or settings is None):
        raise ValueError("実行元と設定が必要です")
    if settings is None:
        settings = read(path)["settings"] if path.exists() else required
    if settings is None or (required and settings != required):
        raise ValueError("前の試験と同じ設定が必要です")
    execution = dict(date=day, inputs=digest(source), settings=settings,
                     models=list(history.MODELS), reused={d: digest(r) for d, r in past.items()})
    fixed(path.parent, day, execution, bool(limit or seal))
    fresh, results = 0, {}
    for d in stages:
        if through and d > through:
            break
        added = 0
        if d in past:
            report = past[d]
        else:
            current = folder / "sessions" / day / d
            if fresh == limit and not (current / "historical" / "protocol" / (d + ".json")).exists():
                break
            report, added = run_day(current, source["packets"][d], execution, min(limit-fresh, daily_limit),
                                    runner, guard=True)
        fresh += added
        results[d] = report
        if progress:
            progress(d, report, added, d in past)
        if "protocol" not in report or (added and report.get("failure")):
            break
    if seal or sealed:
        if list(results) != stages or any("protocol" not in r for r in results.values()):
            raise ValueError("全日の回答がそろっていません")
        mark = dict(date=day, execution=digest(execution), trials={d: digest(r) for d, r in results.items()})
        fixed(folder / "sealed", day, dict(mark, checksum=digest(mark)), seal)
    return results, fresh


def verified_results(folder, inputs):
    day = inputs[0]["date"]
    if not (folder / "sealed" / (day + ".json")).exists():
        raise ValueError("価格を調べる前に全日分の対話を確定してください")
    return conduct(folder, inputs)[0]


def counts(results, past):
    own = trial.counts({d: r for d, r in results.items() if d not in past})
    prior = {d: dict(r, logs=[*r["logs"], *r["reused"]]) for d, r in results.items() if d in past}
    return own, trial.counts(prior)


def add_options(parser):
    parser.add_argument("--from-month", type=date.fromisoformat, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--prior", type=Path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--seal", action="store_true")
    parser.add_argument("--check-inputs", action="store_true")
    args = parser.parse_args(argv)
    if args.limit and (args.seal or not args.codex):
        parser.error("新規依頼では公式CLIを指定し、確定と分けてください")
    if args.check_inputs and (args.limit or args.seal or args.through):
        parser.error("入力の確認は上限0で単独実行してください")
    folder = private_folder(args.folder)
    inputs = load(folder, args.from_month, args.as_of, args.prior)
    source, past, required = inputs
    print("対象", len(source["packets"]), "日、過去と同じ日", list(past), flush=True)
    print("再利用する依頼", counts(past, past)[1], flush=True)
    if args.check_inputs:
        print("入力と過去の記録を照合。新規依頼なし")
        return 0
    settings = runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        settings = chatgpt_research.settings(exe)
        for model in history.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    def progress(d, report, added, reused):
        print(d, report["state"], report.get("stopped_at", ""),
              "再利用" if reused else "新規" + str(added),
              "確定可" if "protocol" in report else "途中", flush=True)

    end = args.through.isoformat() if args.through else None
    results, fresh = conduct(folder, inputs, settings, args.limit, runner, through=end,
                             seal=args.seal, progress=progress)
    print("今回の新規", fresh, "月初分で完了した依頼", counts(results, past)[0])
    stop = end or max(source["packets"])
    return int(stop not in results or any(r["state"] == "held" for r in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
