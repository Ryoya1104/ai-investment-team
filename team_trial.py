"""架空2社で端末内のモデルを試す。回答を保存し、同じ依頼を繰り返さない。"""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from earnings_study import read
import light_brief
import local_analyst
import model_calls
import team_debate
from swing.forward import digest
from swing.record_store import save_once


class Session:
    def __init__(self, out, brief, model, settings, runner, limit):
        if (type(limit) is not int or limit < 0 or not model.strip() or not settings):
            raise ValueError("実行設定と呼び出し上限を指定してください")
        self.day = brief["packet"]["date"]
        self.brief = brief
        self.out = out
        self.runner = runner
        self.limit = limit
        self.calls = []
        self.plan = dict(date=self.day, model=model, settings=settings, stage="synthetic_team",
                         cutoff=brief["packet"]["inputs"]["decision_time"], input_sha256=brief["input_sha256"],
                         on_failure="hold", attempts=1)
        self.pin(out / "plan", self.plan)

    def pin(self, folder, record):
        if self.runner is None:
            if self.limit or digest(read(folder / f"{self.day}.json")) != digest(record):
                raise ValueError("保存済みの試験条件または結果に違いがあります")
        else:
            save_once(folder, self.day, record, indent=2)

    def __call__(self, job):
        name = job["label"] + "-" + job["role"]
        info = dict(task=dict(prompt=job["prompt"]), prompt_hash=team_debate.identity(self.brief, job))
        plan = dict(self.plan, repeat=1, tasks={name: info})
        (_, folder, identity), = model_calls.jobs(self.out, plan)
        self.pin(folder / "request", dict(date=self.day, job=job, identity=identity))
        status, response = model_calls.response_for(folder, identity)
        fresh = False
        if status == "pending" and self.limit > 0:
            self.limit -= 1
            fresh = True

            def run(model, prompt):
                return self.runner(model, prompt, job["schema"])

            try:
                model_calls.collect(self.out, plan, run, 1)
            except Exception:
                if model_calls.response_for(folder, identity)[0] != "failed":
                    raise
            status, response = model_calls.response_for(folder, identity)
        log = dict(name=name, status=status, fresh=fresh, prompt=identity["prompt"])
        self.calls.append(log)
        if response is None:
            return None
        if response["model"] != self.plan["model"]:
            raise ValueError("回答のモデルが計画と異なります")
        log.update(tokens=response["tokens"], ms=response["ms"])
        return response["text"]


def local_session(root, out, engine, weights, limit):
    _, brief = light_brief.demo(root)
    model, settings, _ = local_analyst.setup(engine, weights, {"protocol": "team-choice-v2"})

    def run(name, prompt, schema):
        return local_analyst.infer(engine.resolve(), weights.resolve(), name, prompt, schema)

    return Session(out, brief, model, json.loads(settings), run, limit)


def arguments(description, argv, *, review=False, probe=False):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--demo", action="store_true", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--limit", type=int, required=True, help="今回の新規呼び出し上限。0は保存済みだけで再現")
    if probe:
        parser.add_argument("--baseline", type=Path, required=True)
    if review:
        parser.add_argument("--capital", type=int, required=True)
        parser.add_argument("--risk-pct", type=float, required=True)
        parser.add_argument("--positions", type=int, required=True)
        parser.add_argument("--earnings-days", type=int, required=True)
    args = parser.parse_args(argv)
    if args.out.resolve().is_relative_to(Path(__file__).resolve().parent):
        parser.error("モデルの記録はリポジトリ外を指定してください")
    return args


def main(argv=None):
    args = arguments(__doc__, argv)
    with tempfile.TemporaryDirectory() as folder:
        session = local_session(Path(folder), args.out, args.engine, args.weights, args.limit)
        rows = team_debate.discuss(session.brief, session)
    print("架空2社", session.day, "新規試行", sum(r["fresh"] for r in session.calls),
          "回答記録", sum(r["status"] == "completed" for r in session.calls))
    for label, row in rows.items():
        print(label, row["status"], "議論", len(row["debate"]), "件")


if __name__ == "__main__":
    main()
