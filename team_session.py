"""ChatGPTの既存の契約枠で役ごとに研究用資料を比較する。注文機能なし。"""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import chatgpt_research
from earnings_study import read
import model_calls
from swing.forward import JST, digest
from swing.record_store import save_once
from team_examples import fictional
import team_exchange
import team_inputs


class Pending(Exception):
    """上限・中断・実行元の失敗。別の役に不完全な記録を渡さない。"""

    reason = "unavailable"


class LimitReached(Pending):
    """未実施の依頼があるまま新規上限に達した。"""

    reason = "limit"


def source(path):
    if path is None:
        rows = fictional()
        return dict(kind="fictional", cutoff=None, source_sha256=digest(rows)), team_exchange.public_cases(rows)
    snapshot = team_inputs.load(path)
    data = snapshot["report"]
    if data["model_calls"] or not data["rows"]:
        raise ValueError("固定済みの未評価の研究資料を指定してください")
    meta = dict(kind="light_research", cutoff=data["cutoff"], source_sha256=digest(snapshot))
    cases = team_exchange.public_cases(data["rows"], include_flat=snapshot["version"] >= 2,
                                       defer_rebound=snapshot["version"] >= 3)
    if snapshot["version"] >= 4:
        cases = team_exchange.financial_cases(cases, data.get("filing_notes", {}))
    return meta, cases


def fixed(folder, day, data, writing):
    path = folder / (day + ".json")
    if not path.exists() and writing:
        save_once(folder, day, data, indent=2)
    if not path.exists() or digest(read(path)) != digest(data):
        raise ValueError("記録の内容が異なるか記録がありません")


def plan_for(out, source_info, cases, model=None, settings=None):
    folder = out / "plan"
    paths = list(folder.glob("*.json"))
    if len(paths) > 1 or (not paths and (not model or not settings or (out / "calls").exists())):
        raise ValueError("一つの試験につき一つの計画が必要です")
    previous = read(paths[0]) if paths else {}
    day = paths[0].stem if paths else datetime.now(JST).date().isoformat()
    plan = dict(date=day, version=1, **source_info, cases_sha256=digest(cases), attempts=1,
                on_failure="hold", model=model or previous["model"], settings=settings or previous["settings"])
    fixed(folder, day, dict(plan, checksum=digest(plan)), not paths)
    return plan


class TimedRunner:
    """各依頼を保存して開始する直前に、研究の締め切りを確認する。"""
    def __init__(self, runner, clock, deadline):
        self.runner, self.clock, self.deadline = runner, clock, deadline

    def __call__(self, model, job):
        return self.runner(model, job)

    def ready(self):
        return self.clock() < self.deadline


class Session:
    def __init__(self, out, plan, limit, runner):
        if type(limit) is not int or limit < 0 or (limit and runner is None):
            raise ValueError("新規の上限と実行元が不正です")
        self.out, self.plan = out, plan
        self.runner, self.limit = runner, limit
        self.logs = []
        self.fresh = 0
        self.recorded = set()
        for folder in ("review", "with-probe"):
            path = self.out / folder / (plan["date"] + ".json")
            if path.exists():
                saved = read(path)
                if saved.pop("checksum") != digest(saved) or saved["plan"] != digest(plan):
                    raise ValueError("試験の集計が変わりました")
                self.recorded.update(row["name"] for row in saved["logs"])

    def __call__(self, job):
        day = self.plan["date"]
        name = job["name"]
        folder = self.out / "calls" / name
        key = dict(date=day, job=name, plan=digest(self.plan), prompt=digest(job))
        status, answer = model_calls.response_for(folder, key)
        pending = status == "pending"
        if pending and (folder.exists() or name in self.recorded):
            raise ValueError("保存済みの試行記録の一部がありません")
        if pending and self.fresh >= self.limit:
            raise LimitReached(name)
        if pending and isinstance(self.runner, TimedRunner) and not self.runner.ready():
            raise LimitReached(name)
        fixed(folder / "request", day, dict(date=day, job=job, identity=key), pending)
        if pending:
            with (folder / "started").open("x", encoding="ascii") as marker:
                marker.write(digest(key))
            self.fresh += 1
            start = datetime.now(JST).isoformat()
            try:
                answer = self.runner(self.plan["model"], job)
                item = dict(key, response=answer)
            except Exception as exc:
                # エラーの本文やプロセス出力は保存しない。
                item = dict(key, error=type(exc).__name__)
            item.update(started_at=start, finished_at=datetime.now(JST).isoformat())
            save_once(folder, day, dict(item, checksum=digest(item)), indent=2)
            status, answer = model_calls.response_for(folder, key)
        log = dict(name=name, status=status, request=digest(job))
        self.logs.append(log)
        if status != "completed":
            raise Pending(name)
        if answer["reported_model"] not in (None, self.plan["model"]):
            raise ValueError("応答モデルが異なります")
        result = read(folder / (day + ".json"))
        log.update(record=digest(result), started=result["started_at"], finished=result["finished_at"],
                   **{k: answer[k] for k in ("reported_model", "ms", "input_tokens",
                                            "cached_input_tokens", "output_tokens")})
        return answer["text"]


def evaluate(out, plan, cases, limit=0, runner=None, *, probe=False):
    if plan["cases_sha256"] != digest(cases):
        raise ValueError("計画と資料が一致しません")
    session = Session(out, plan, limit, runner)
    day = plan["date"]
    try:
        result = team_exchange.review(cases, session, probe=probe)
    except Pending as e:
        return dict(state="held", stopped_at=str(e), stop_reason=e.reason, logs=session.logs), session.fresh
    stats = team_exchange.stability(cases, result)
    complete = result["complete"] and all(not row["incomplete"] for row in stats.values())
    report = dict(date=day, plan=digest(plan), logs=session.logs, comparison=result,
                  stability=stats, state="complete" if complete else "held")
    folder = out / ("with-probe" if probe else "review")
    fixed(folder, day, dict(report, checksum=digest(report)), bool(limit))
    return report, session.fresh


def run(out, path, limit, probe, exe=None, model=None):
    out = team_inputs.private_folder(out)
    info, cases = source(path)
    settings = None
    runner = None
    if limit:
        if not exe or not model:
            raise ValueError("新規実行にはCLIとモデルを明示してください")
        exe = exe.resolve(strict=True)
        chatgpt_research.arguments(exe, "schema", model)
        settings = chatgpt_research.settings(exe)

        def runner(requested, job):
            return chatgpt_research.infer(exe, requested, job)

    plan = plan_for(out, info, cases, model, settings)
    return evaluate(out, plan, cases, limit, runner, probe=probe)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--input", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, required=True, help="今回の新規上限。0で記録だけを照合")
    parser.add_argument("--probe", action="store_true", help="強気を固定し弱気の分野と項目順を比較")
    parser.add_argument("--codex", type=Path, help="ChatGPTログイン済みの公式CLI")
    parser.add_argument("--model")
    args = parser.parse_args(argv)
    if args.limit < 0:
        parser.error("負の上限は指定できません")
    report, fresh = run(args.out, args.input, args.limit, args.probe, args.codex, args.model)
    print("架空" if args.demo else "研究用", report["state"], "新規", fresh, "記録", len(report["logs"]))
    if "comparison" in report:
        result = report["comparison"]
        print("研究上の優先　単独", result["single"], "統括", result["lead"])
        for key, s in report["stability"].items():
            print(key, "比較", len(s["compared"]), "主な反証が変化", len(s["focus_changed"]),
                  "不備", len(s["incomplete"]))
        for label, row in result["rows"].items():
            if not row["統括"] or not row["単独"]:
                print(label, "保留　欠落・不正な回答あり")
    else:
        print("保留箇所", report["stopped_at"])
    return int(report["state"] != "complete")


if __name__ == "__main__":
    raise SystemExit(main())
