"""保存した架空13例で、根拠の表示とモデルによる選択を分けて試す。"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import analyst_trial
import grounded_facts
import local_analyst
import model_calls
from earnings_study import read
from swing.dividends import unique
from swing.forward import digest
from swing.record_store import save_once

DAY = analyst_trial.DAY
AS_OF = analyst_trial.AS_OF


def problem(task, expected):
    facts = grounded_facts.facts(task)
    prompt = grounded_facts.prompt(task, AS_OF, facts)
    fields = dict(focus=dict(enum=list(facts)),
                  verdict=dict(enum=["recommend", "not_recommend", "insufficient"]),
                  confidence=dict(enum=["high", "mid", "low"]))
    schema = dict(type="object", properties=fields, required=list(fields), additionalProperties=False)
    return dict(task=dict(prompt=prompt), prompt_hash=digest(prompt), role=task.ai,
                schema=schema, facts=facts, expected=expected)


def problems():
    initial = analyst_trial.cases("references")
    extra = analyst_trial.cases("extra")
    if initial.keys() & extra.keys():
        raise ValueError("試験例の重複があります")
    return {key: problem(task, expected) for key, (task, expected) in (initial | extra).items()}


def protocol(model, settings):
    if not all(isinstance(s, str) and s.strip() for s in (model, settings)):
        raise ValueError("モデルと実行設定の版が必要です")
    sources = [Path(__file__), Path(grounded_facts.__file__), Path(model_calls.__file__)]
    return dict(date=DAY, as_of=AS_OF, stage="synthetic_facts", model=model, settings=settings,
                repeat=1, tasks=problems(),
                version={p.name: digest(p.read_text(encoding="utf-8")) for p in sources})


def parse(item, text):
    answer = json.loads(text.strip().removesuffix("[end of text]").rstrip(), object_pairs_hook=unique)
    fields = item["schema"]["properties"]
    if (not isinstance(answer, dict) or set(answer) != set(fields)
            or any(answer[k] not in spec["enum"] for k, spec in fields.items())):
        raise ValueError("担当の選択が資料の範囲外です")
    return answer


def check(out):
    plan = read(out / "plan" / (DAY + ".json"))
    if digest(plan) != digest(protocol(plan["model"], plan["settings"])):
        raise ValueError("事前に固定した資料または検査コードが変わりました")
    rows = []
    tokens = elapsed = 0
    for key, folder, identity in model_calls.jobs(out, plan):
        item = plan["tasks"][key]
        status, response = model_calls.response_for(folder, identity)
        row = dict(job=identity["job"], role=item["role"], status=status,
                   expected=item["expected"], matched=False)
        rows.append(row)
        if response is None:
            continue
        tokens += response["tokens"]
        elapsed += response["ms"]
        if response["model"] != plan["model"]:
            raise ValueError("事前設定と異なるモデルです")
        try:
            choice = parse(item, response["text"])
        except ValueError:
            row.update(status="invalid")
            continue
        # 判断と、事前の資料から取り出した事実を別々に残す。
        row.update(status="valid", matched=choice["verdict"] == item["expected"],
                   choice=choice, fact=item["facts"][choice["focus"]])
    return dict(date=DAY, as_of=AS_OF, stage=plan["stage"], model=plan["model"], plan=digest(plan),
                planned=len(rows), started=sum(r["status"] != "pending" for r in rows),
                valid=sum(r["status"] == "valid" for r in rows), matched=sum(r["matched"] for r in rows),
                tokens=tokens, ms=elapsed, rows=rows)


def run(out, model, settings, runner, *, limit=1):
    if type(limit) is not int or limit < 1:
        raise ValueError("呼び出し上限は正の整数にしてください")
    plan = protocol(model, settings)
    save_once(out / "plan", DAY, plan, indent=2)
    check(out)
    model_calls.collect(out, plan, runner, limit)
    return check(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    trial = sub.add_parser("run")
    for name in ("engine", "weights", "out"):
        trial.add_argument("--" + name, type=Path, required=True)
    trial.add_argument("--limit", type=int, default=1)
    sub.add_parser("check").add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            shapes = {v["task"]["prompt"]: v["schema"] for v in problems().values()}
            result = run(args.out, *local_analyst.setup(args.engine, args.weights, shapes), limit=args.limit)
        else:
            result = check(args.out)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(args.command == "check" and result["valid"] != result["planned"])
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
