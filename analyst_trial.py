"""4担当の架空の判断例を固定し、最初のモデル回答だけを点検する。"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, replace
from pathlib import Path

import evidence_keys
import model_calls
import news_analyst as news
import trial_judgment as examples
from earnings_study import read
from model_calls import jobs, response_for
from swing import analyst
from swing.analyst import build_prompt, check_answer
from swing.daily import AiTask
from swing.dividends import unique
from swing.forward import digest
from swing.materials import render_materials
from swing.record_store import save_once

AS_OF = "2026-03-10T16:30:00+09:00"
DAY = AS_OF[:10]
VARIANTS = ("original", "references", "extra", "news-events")


def cases(variant="original"):
    if variant not in VARIANTS:
        raise ValueError("不明な試験方式です")
    if variant == "news-events":
        return {key: pair for key, pair in cases("references").items() if pair[0].ai == "news"}
    items = {}
    for key, role, values, expected, _ in examples.CASES:
        initial = key in ("T1", "B2", "F1")
        include = not initial if variant == "extra" else initial
        if not include or expected is None:
            continue
        materials = examples._materials(role, values)
        text = render_materials(materials, AS_OF, "架空資料")
        prompt = build_prompt(role, "S01", AS_OF, text)
        items[key] = (AiTask("11110", role, "S01", materials, prompt), expected)
    if variant != "extra":
        items.update(news_cases())
    if variant != "original":
        items = {k: (replace(task, prompt=evidence_keys.prompt(task, AS_OF)), expected)
                 for k, (task, expected) in items.items()}
    return items


def news_cases():
    batch = news.demo()
    items = {"N1": (news.task_for(batch, "S01"), "insufficient")}
    for key, headline, fact, risk, expected in (
        ("N2", "主要顧客が契約を解除", "来月から定期受注が半減。会社は通期営業赤字に下方修正。",
         "固定費削減が進まず、追加損失が発生する可能性がある。", "not_recommend"),
        ("N3", "継続契約の新規獲得", "今月から3年間の月額契約を締結。通期営業利益予想を30%上方修正。",
         "新規顧客への売上集中が進む。", "recommend"),
    ):
        row = dict(batch["events"][0], headline=headline, fact=fact, risk=risk)
        items[key] = (news.task_for(dict(batch, events=[row]), "S01"), expected)
    return items


def protocol(model, settings, repeat=1, *, variant="original"):
    if not all(isinstance(x, str) and x.strip() for x in (model, settings)):
        raise ValueError("モデルと実行設定の版が必要です")
    if type(repeat) is not int or repeat < 1:
        raise ValueError("試行数は正の整数で指定してください")
    tasks = {k: dict(task=asdict(t), expected=expected, prompt_hash=digest(t.prompt))
             for k, (t, expected) in cases(variant).items()}
    sources = [Path(p) for p in (__file__, news.__file__, analyst.__file__, model_calls.__file__)]
    result = dict(date=DAY, as_of=AS_OF, model=model, settings=settings, repeat=repeat, tasks=tasks,
                  stage="synthetic")
    if variant != "original":
        result["variant"] = variant
        sources.append(Path(evidence_keys.__file__))
    result["version"] = {p.name: digest(p.read_text(encoding="utf-8")) for p in sources}
    return result


def prepare(out, model, settings, repeat=1, *, variant="original"):
    plan = protocol(model, settings, repeat, variant=variant)
    return save_once(out / "plan", DAY, plan, indent=2)


def load_plan(out, *, regrade=False):
    plan = read(out / "plan" / (DAY + ".json"))
    expected = protocol(plan["model"], plan["settings"], plan["repeat"], variant=plan.get("variant", "original"))
    if regrade:
        # 読み取り専用の再検査に限り、指示文・期待値を変えずに判定処理を更新できる。
        expected = dict(expected, version=plan["version"])
    if plan != expected:
        raise ValueError("固定済みの指示文または試験コードが変わりました")
    return plan


def run(out, model, settings, runner, *, repeat=1, limit=None, variant="original"):
    """runner(model, prompt) は外部で用意。各呼び出しの直前に排他的に試行を確保する。"""
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("呼び出し上限が不正です")
    prepare(out, model, settings, repeat, variant=variant)
    plan = load_plan(out)
    if any(row["status"] == "wrong_model" for row in check(out)["rows"]):
        raise ValueError("記録のモデルが事前設定と違います")
    model_calls.collect(out, plan, runner, limit)
    return check(out)


def evaluate(task, text, *, references=False, news_events=False):
    try:
        # llama-completion がJSONの直後に付ける表示用の終了マーカーだけを除く。
        body = text.strip().removesuffix("[end of text]").rstrip()
        if body.startswith("```json\n") and body.endswith("```"):
            body = body[8:-3].strip()
        answer = json.loads(body, object_pairs_hook=unique)
        if not isinstance(answer, dict):
            raise ValueError
        if references or news_events:
            answer = evidence_keys.expand(task, answer)
        errors = (news.validate(task, answer) if task.ai == "news"
                  else check_answer(answer, task.materials, task.ai))
        if news_events and not errors:
            errors = evidence_keys.check_event(task, answer["exit_hint"])
        if task.ai != "news" and not errors and answer.get("exit_hint"):
            cites = answer["exit_hint"].get("evidence")
            valid = [asdict(m) for m in task.materials]
            if not isinstance(cites, list) or any(c not in valid for c in cites):
                errors.append("出口条件の引用が資料にありません")
        return answer.get("verdict"), errors
    except (ValueError, KeyError, AttributeError, TypeError):
        return None, ["回答の形式が不正です"]


def check(out, *, regrade=False):
    plan = load_plan(out, regrade=regrade)
    variant = plan.get("variant", "original")
    tasks = cases(variant)
    rows = []
    tokens = elapsed = 0
    for key, folder, identity in jobs(out, plan):
        status, response = response_for(folder, identity)
        row = dict(job=identity["job"], status=status, matched=False)
        rows.append(row)
        if response is None:
            continue
        elapsed += response["ms"]
        tokens += response["tokens"]
        if response["model"] != plan["model"]:
            row.update(status="wrong_model")
            continue
        task, expected = tasks[key]
        verdict, errors = evaluate(task, response["text"], references=variant != "original",
                                   news_events=variant == "news-events")
        row.update(status="invalid" if errors else "valid", verdict=verdict, expected=expected,
                   matched=not errors and expected == verdict, errors=errors)
    current = protocol(plan["model"], plan["settings"], plan["repeat"], variant=variant)["version"]
    return dict(date=DAY, as_of=plan["as_of"], stage=plan["stage"], model=plan["model"], plan=digest(plan),
                variant=variant, regraded=plan["version"] != current, evaluator=digest(current),
                planned=len(rows), started=sum(r["status"] != "pending" for r in rows),
                valid=sum(r["status"] == "valid" for r in rows), matched=sum(r["matched"] for r in rows),
                tokens=tokens, ms=elapsed, rows=rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "check", "regrade"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model")
    parser.add_argument("--settings")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--variant", choices=VARIANTS, default="original")
    args = parser.parse_args(argv)
    try:
        if args.action == "prepare":
            print(prepare(args.out, args.model, args.settings, args.repeat, variant=args.variant))
            return 0
        result = check(args.out, regrade=args.action == "regrade")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(result["planned"] != result["matched"])
    except (ValueError, TypeError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
