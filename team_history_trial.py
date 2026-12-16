"""復元した過去の各日を別の会話で検討する。後日の値動きは読み込まない。"""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
from pathlib import Path

import chatgpt_research
from earnings_study import read
from light_windows import root_dir
from swing.forward import digest
import team_cross
import team_dialogue
import team_exchange as ex
import team_extension
import team_history as history
from team_inputs import private_folder
import team_session as trial
import team_synthesis


def examine(cases, call, *, notes=None):
    notes = notes or {}
    if not cases:
        return dict(state="no_candidates")
    first = ex.review(cases, lambda job: call("peer" if job["name"] in ("bear", "risk") else "original", job))
    if not first["complete"]:
        return dict(state="held", stopped_at="initial", initial=first)
    if first["lead"] != ex.SKIP or first["single"] != ex.SKIP:
        raise ValueError("過去の研究で優先対象を選べません")
    base = dict(comparison=first)
    issues = team_cross.targets(cases, base, notes)
    dialogue = team_dialogue.discuss(cases, issues, call)
    if dialogue["state"] == "held":
        return dict(state="held", stopped_at="dialogue", initial=first, dialogue=dialogue)
    material, debate = team_synthesis.packet(cases, base, notes, dialogue, light=True)
    study = team_synthesis.study(material, debate, call)
    return dict(state="held" if study["state"] == "held" else "complete",
                initial=first, dialogue=dialogue, test=study)


class RecordedFailure(Exception):
    """実行を開始したが応答しなかった試行。呼び出し上限による中断とは異なる。"""


class Baseline:
    """確定済みの初回だけを照合する。別日・別担当・別設定から転用しない。"""

    def __init__(self, folder, source, settings):
        day = source["date"]
        self.records = verified_results(folder, source)
        self.sessions = folder / "sessions" / day
        plan = read(folder / "execution" / (day + ".json"))
        if settings is not None and plan["settings"] != settings:
            raise ValueError("初回と実行設定が異なります")
        self.settings = plan["settings"]
        self.identity = dict(policy="rebound_no_contact_v1", baseline=digest(self.records))

    def match(self, day, actor, job):
        report = self.records[day]
        name = job["name"]
        failure = report.get("failure", {})
        if failure.get("actor") == actor and failure["job"] == name:
            # 応答を得られなかった担当を別の試験でやり直さない。
            raise RecordedFailure(dict(failure, prior=True))
        found = [log for log in report["logs"] if log["actor"] == actor and log["name"] == name
                 and log["request"] == digest(job)]
        if not found:
            return None
        log, = found
        path = self.sessions / day / "historical" / actor / "calls" / name / (day + ".json")
        record = read(path)
        if (digest(record) != log["record"] or record["date"] != day or record["job"] != name
                or record["prompt"] != log["request"]):
            raise ValueError("同じ質問に対する初回の記録が一致しません")
        return record["response"]["text"], log


def day_trial(folder, packet, execution, limit=0, runner=None, baseline=None, *, guard=False):
    cases = ex.public_cases(packet["rows"], include_flat=True, defer_rebound=guard or baseline is not None)
    if any(c["gate"] != "unknown_schedule" or set(c["missing"]) != {"fundamental", "news"} for c in cases.values()):
        raise ValueError("過去の日足以外の情報を検出しました")
    return run_day(folder, packet, execution, cases, min(limit, history.MAX_REQUESTS), runner, baseline, guard)


def run_day(folder, packet, execution, cases, limit, runner, baseline, guard, *, notes=None):
    day = packet["date"]
    spec = dict(date=day, execution=digest(execution), packet=digest(packet), cases=digest(cases))
    plans = [dict(spec, kind="historical", model=model) for model in history.MODELS]

    def experiment(call):
        reused = []

        def once(actor, job):
            if baseline is not None:
                previous = baseline.match(day, actor, job)
                if previous is not None:
                    text, log = previous
                    reused.append(log)
                    return text
            try:
                return call(actor, job)
            except trial.Pending as err:
                path = folder / "historical" / actor / "calls" / job["name"]
                if not (path / "started").exists():
                    raise
                record = path / (day + ".json")
                code = hashlib.sha256(record.read_bytes()).hexdigest() if record.exists() else None
                raise RecordedFailure(dict(actor=actor, job=job["name"], response_sha=code)) from err
        try:
            result = examine(cases, once, notes=notes)
        except RecordedFailure as e:
            result = dict(state="held", stopped_at="runner", failure=e.args[0])
        if guard or baseline is not None:
            result.update(reused=reused, automatic=[k for k, v in cases.items() if v.get("defer_rebound")])
        return result

    return team_extension.paired(folder, *plans, "historical", spec, experiment,
                                 limit, runner)


def conduct(folder, source, settings=None, limit=0, runner=None, *, through=None, seal=False, guarded=False):
    day = source["date"]
    stages = history.origins(source["calendar"])
    if source["settings"] != history.protocol() or set(stages) != set(source["packets"]):
        raise ValueError("登録した日付または条件が異なります")
    if through is not None and through not in stages:
        raise ValueError("試験対象日を指定してください")
    if type(limit) is not int or not 0 <= limit <= len(stages)*history.MAX_REQUESTS:
        raise ValueError("新規依頼の上限が不正です")
    baseline = Baseline(folder, source, settings) if guarded else None
    if guarded:
        folder = folder / "guarded"
        settings = baseline.settings
    execution_path = folder / "execution" / (day + ".json")
    sealed = (folder / "sealed" / (day + ".json")).exists()
    if seal and (limit or through):
        raise ValueError("全日再照合してから記録を確定します")
    if sealed:
        if limit:
            raise ValueError("確定済みの試験で新規依頼はできません")
    if limit and (runner is None or settings is None):
        raise ValueError("実行元と設定が必要です")
    if settings is None:
        settings = read(execution_path)["settings"]
    execution = dict(date=day, inputs=digest(source), settings=settings, models=list(history.MODELS))
    if guarded:
        execution["revision"] = baseline.identity
    trial.fixed(execution_path.parent, day, execution, bool(limit))
    fresh, reports = 0, {}
    for d in stages:
        if through and d > through:
            break
        current = folder / "sessions" / day / d
        if not (current / "historical" / "protocol" / (d + ".json")).exists() and fresh == limit:
            break
        report, added = day_trial(current, source["packets"][d], execution, limit-fresh, runner, baseline)
        fresh += added
        reports[d] = report
        if "protocol" not in report or (added and report.get("failure")):
            break
    if sealed or seal:
        if set(reports) != set(stages) or not all("protocol" in r for r in reports.values()):
            raise ValueError("対象日すべての試行を確認できません")
        record = dict(date=day, execution=digest(execution), trials={d: digest(r) for d, r in reports.items()})
        trial.fixed(folder / "sealed", day, dict(record, checksum=digest(record)), seal)
    return reports, fresh


def verified_results(folder, source, *, guarded=False):
    storage = folder / "guarded" if guarded else folder
    path = storage / "sealed" / (source["date"] + ".json")
    if not path.exists():
        raise ValueError("後日の価格を照合する前に全日分の試行記録を確定してください")
    return conduct(folder, source, guarded=guarded)[0]


def counts(reports):
    return {actor: sum(sum(log["actor"] == actor for log in r.get("logs", []))
                       + (r.get("failure", {}).get("actor") == actor and not r["failure"].get("prior"))
                       for r in reports.values())
            for actor in team_synthesis.MODELS}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--limit", type=int, required=True)
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--seal", action="store_true")
    parser.add_argument("--guarded", action="store_true", help="逆張りの機械保留を同じ日付で補助検証")
    args = parser.parse_args(argv)
    folder = private_folder(args.folder)
    if args.limit and (not args.codex or args.seal):
        parser.error("新規依頼は記録確定とは分け、公式CLIを指定してください")
    source = history.freeze(root_dir(), folder, args.as_of.isoformat())
    settings = runner = None
    if args.limit:
        exe = args.codex.resolve(strict=True)
        settings = chatgpt_research.settings(exe)
        for model in history.MODELS:
            chatgpt_research.arguments(exe, "schema", model)

        def runner(model, job):
            return chatgpt_research.infer(exe, model, job)

    end = args.through.isoformat() if args.through else None
    results, fresh = conduct(folder, source, settings, args.limit, runner, through=end, seal=args.seal,
                             guarded=args.guarded)
    print("新規", fresh, "確定した日別試行の依頼数", counts(results))
    if args.guarded:
        print("再利用", sum(len(r.get("reused", [])) for r in results.values()),
              "逆張りの機械保留", sum(len(r.get("automatic", [])) for r in results.values()))
    for d, r in results.items():
        print(d, r["state"], r.get("stopped_at", ""), "保存済み" if "protocol" in r else "中断")
    stop = end or max(source["packets"])
    return int(stop not in results or any(r["state"] == "held" for r in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
