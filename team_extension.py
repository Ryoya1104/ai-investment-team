"""完了済みの試験を固定し、別の問いだけを追加する。"""
from __future__ import annotations

import argparse
from pathlib import Path

import chatgpt_research
from light_windows import root_dir
from swing.forward import digest
import team_inputs
import team_notes
import team_session


def baseline(out, path):
    info, cases = team_session.source(path)
    plan = team_session.plan_for(out, info, cases)
    first, _ = team_session.evaluate(out, plan, cases, probe=True)
    if first["state"] != "complete":
        raise ValueError("元の比較試験が未完了です")
    notes = {}
    if path is not None:
        data = team_inputs.load(path)
        if digest(data) != info["source_sha256"]:
            raise ValueError("固定資料が変わりました")
        restored = team_notes.restore(root_dir(), data["report"])
        notes = {k: row["notes"] for k, row in restored.items()}
    return plan, cases, first, notes


def conduct(out, plan, first, name, spec, experiment, limit=0, runner=None):
    day = plan["date"]
    folder = out / name
    record = dict(date=day, trial=digest(first), name=name, spec=spec, requested=plan["model"],
                  settings=plan["settings"])
    team_session.fixed(folder / "protocol", day, record, bool(limit))
    finished = folder / "result" / (day + ".json")
    key = dict(plan, extension=digest(record))
    session = team_session.Session(folder, key, 0 if finished.exists() or runner is None else limit, runner)
    try:
        result = experiment(session)
    except team_session.Pending as e:
        if finished.exists():
            raise ValueError("完了済みの追加試験の依頼記録が欠落しています") from e
        return dict(state="held", stopped_at=str(e), stop_reason=e.reason), session.fresh
    data = dict(date=day, protocol=digest(record), logs=session.logs, **result)
    team_session.fixed(folder / "result", day, dict(data, checksum=digest(data)), bool(limit))
    return data, session.fresh


def paired(out, plan, alternate, name, spec, experiment, limit=0, runner=None):
    """モデルごとの記録を分離し、2モデル合計の上限まで実行する。"""
    folder, day = out / name, plan["date"]
    team_session.fixed(folder / "protocol", day, spec, bool(limit))
    sessions = {role: team_session.Session(folder / role, {**p, name: digest(spec)}, limit, runner)
                for role, p in (("original", plan), ("peer", alternate))}
    logs = []
    complete = (folder / "result" / (day + ".json")).exists()

    def call(role, job):
        current = sessions[role]
        remaining = limit - sum(s.fresh for s in sessions.values())
        current.limit = current.fresh + (0 if complete else remaining)
        text = current(job)
        logs.append(dict(current.logs[-1], actor=role))
        return text

    try:
        result = experiment(call)
    except team_session.Pending as e:
        if complete:
            raise ValueError("完了した対話の試行記録がありません") from e
        result = dict(state="held", stopped_at=str(e), stop_reason=e.reason)
    else:
        record = dict(result, date=day, protocol=digest(spec), logs=logs)
        team_session.fixed(folder / "result", day, dict(record, checksum=digest(record)), bool(limit))
        result = record
    return result, sum(s.fresh for s in sessions.values())


def arguments(doc, argv):
    parser = argparse.ArgumentParser(description=doc)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--input", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--model")
    args = parser.parse_args(argv)
    if args.limit < 0:
        parser.error("新規上限は0以上です")
    if args.limit and not (args.codex and args.model):
        parser.error("初回と同じCLIとモデルを指定してください")
    args.out = team_inputs.private_folder(args.out)
    return args


def executor(args, plan):
    if not args.limit:
        return None
    exe = args.codex.resolve(strict=True)
    if args.model != plan["model"] or chatgpt_research.settings(exe) != plan["settings"]:
        raise ValueError("元の試験とモデルまたは設定が異なります")
    return lambda model, job: chatgpt_research.infer(exe, model, job)
