"""根拠の表示を固定した架空試験で回答順と判定記号を別々に比較する。"""
from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from pathlib import Path

import grounded_trial as trial
import local_analyst
import model_calls
from earnings_study import read
from swing.forward import digest
from swing.record_store import save_once

ARMS = {"first": (True, False), "symbols": (False, True), "both": (True, True)}
CODES = {"recommend": "A", "not_recommend": "B", "insufficient": "C"}


def variant(item, arm):
    first, symbols = ARMS[arm]
    prompt = item["task"]["prompt"]
    props = item["schema"]["properties"]
    if symbols:
        # 置換は指示の判定欄に限定し、資料に含まれる文字列はそのままにする。
        head, instructions = prompt.rsplit("</materials>", 1)
        for word in ("not_recommend", "recommend", "insufficient"):
            if instructions.count(word) != 1:
                raise ValueError("判定の選択肢が変わりました")
            instructions = instructions.replace(word, CODES[word])
        prompt = head + "</materials>" + instructions
        props = dict(props, verdict=dict(enum=list(CODES.values())))
    if first:
        props = {k: props[k] for k in ("verdict", "focus", "confidence")}
    schema = dict(item["schema"], properties=props, required=list(props))
    return dict(task=dict(prompt=prompt), prompt_hash=digest(prompt), schema=schema, expected=item["expected"])


def reference(baseline):
    report = trial.check(baseline)
    if report["valid"] != report["planned"]:
        raise ValueError("対照の初回回答が全件必要です")
    if any(list(row["choice"]) != ["focus", "verdict", "confidence"] for row in report["rows"]):
        raise ValueError("対照の回答順が違います")
    old = read(baseline / "plan" / (trial.DAY + ".json"))
    return report, old


def protocols(report, old):
    sources = [Path(__file__), Path(model_calls.__file__), Path(trial.__file__)]
    common = dict(date=trial.DAY, as_of=trial.AS_OF, model=old["model"], repeat=1,
                  stage="synthetic_choices", baseline=digest(report), base_settings=old["settings"],
                  version={p.name: digest(p.read_text(encoding="utf-8")) for p in sources})
    return {name: dict(common, arm=name, tasks={k: variant(v, name) for k, v in old["tasks"].items()})
            for name in ARMS}


def evaluate(out, plan):
    saved = read(out / "plan" / (trial.DAY + ".json"))
    if digest(saved) != digest(plan):
        raise ValueError("対照または比較条件が変わりました")
    rows = []
    tokens = elapsed = 0
    for key, folder, identity in model_calls.jobs(out, plan):
        status, reply = model_calls.response_for(folder, identity)
        item = plan["tasks"][key]
        row = dict(job=identity["job"], status=status, expected=item["expected"], matched=False)
        rows.append(row)
        if reply is None:
            continue
        if reply["model"] != plan["model"]:
            raise ValueError("応答したモデルが対照と違います")
        tokens += reply["tokens"]
        elapsed += reply["ms"]
        try:
            choice = trial.parse(item, reply["text"])
            if list(choice) != item["schema"]["required"]:
                raise ValueError("実際の回答順が指定と違います")
        except ValueError:
            row.update(status="invalid")
            continue
        if ARMS[plan["arm"]][1]:
            choice["verdict"] = {v: k for k, v in CODES.items()}[choice["verdict"]]
        row.update(status="valid", choice=choice, matched=choice["verdict"] == item["expected"])
    return dict(rows=rows, tokens=tokens, ms=elapsed, plan=digest(plan))


def summary(result, reference_rows):
    rows = result["rows"]
    pairs = [(r, reference_rows[r["job"]]) for r in rows if r["status"] == "valid"]
    return dict(result, planned=len(rows), started=sum(r["status"] != "pending" for r in rows),
                valid=len(pairs), matched=sum(r["matched"] for r in rows),
                counts=dict(Counter(r["choice"]["verdict"] for r, _ in pairs)),
                changed=sum(r["choice"]["verdict"] != b["choice"]["verdict"] for r, b in pairs),
                gained=sum(r["matched"] and not b["matched"] for r, b in pairs),
                lost=sum(not r["matched"] and b["matched"] for r, b in pairs))


def compare(baseline, out, *, execution=None, limit=1):
    base, old = reference(baseline)
    plans = protocols(base, old)
    if execution is not None:
        if type(limit) is not int or limit <= 0:
            raise ValueError("呼び出し上限を正の整数で指定してください")
        model, settings, infer = execution
        if model != old["model"] or settings != old["settings"]:
            raise ValueError("対照とモデルまたは実行条件が異なります")
        for arm, plan in plans.items():
            save_once(out / arm / "plan", trial.DAY, plan, indent=2)
    # 比較のどこかに不整合があれば、別の条件の呼び出しも始めない。
    prior = {k: evaluate(out / k, plan) for k, plan in plans.items()}
    if execution is not None:
        for arm, plan in plans.items():
            if not limit:
                break
            shapes = {t["task"]["prompt"]: t["schema"] for t in plan["tasks"].values()}

            def respond(name, prompt, forms=shapes):
                nonlocal limit
                limit -= 1
                return infer(name, prompt, forms[prompt])

            model_calls.collect(out / arm, plan, respond, limit)
            prior[arm] = evaluate(out / arm, plan)
    refs = {r["job"]: r for r in base["rows"]}
    groups = {k: summary(v, refs) for k, v in {"base": base, **prior}.items()}
    return dict(date=trial.DAY, as_of=trial.AS_OF, stage="synthetic_choices", model=base["model"],
                baseline=digest(base), arms=groups)


def setup(engine, weights):
    # 元の出力形式で実行設定の一致を先に確かめる。変更後の形式は各計画で固定。
    shapes = {v["task"]["prompt"]: v["schema"] for v in trial.problems().values()}
    model, settings, _ = local_analyst.setup(engine, weights, shapes)

    def infer(name, prompt, shape):
        return local_analyst.infer(engine.resolve(), weights.resolve(), name, prompt, shape)

    return model, settings, infer


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    for command in (run, sub.add_parser("check")):
        command.add_argument("--baseline", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True)
    run.add_argument("--engine", type=Path, required=True)
    run.add_argument("--weights", type=Path, required=True)
    run.add_argument("--limit", type=int, default=1)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            settings = setup(args.engine, args.weights)
            result = compare(args.baseline, args.out, execution=settings, limit=args.limit)
        else:
            result = compare(args.baseline, args.out)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        complete = all(v["planned"] == v["valid"] for v in result["arms"].values())
        return int(args.command == "check" and not complete)
    except (ValueError, TypeError, OSError, KeyError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
