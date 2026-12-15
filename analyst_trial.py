"""4担当の架空の判断例を固定し、最初のモデル回答だけを点検する。"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict, replace
from pathlib import Path

import evidence_keys
import news_analyst as news
import trial_judgment as examples
from earnings_study import read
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
    sources = [Path(p) for p in (__file__, news.__file__, analyst.__file__)]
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


def jobs(out, plan):
    fingerprint = digest(plan)
    for index in range(plan["repeat"]):
        for key, task in plan["tasks"].items():
            label = f"{key}-{index + 1}"
            folder = out / "responses" / label
            identity = dict(date=DAY, job=label, plan=fingerprint, prompt=task["prompt_hash"])
            yield key, folder, identity


def run(out, model, settings, runner, *, repeat=1, limit=None, variant="original"):
    """runner(model, prompt) は外部で用意。各呼び出しの直前に排他的に試行を確保する。"""
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("呼び出し上限が不正です")
    prepare(out, model, settings, repeat, variant=variant)
    plan = load_plan(out)
    if any(row["status"] == "wrong_model" for row in check(out)["rows"]):
        raise ValueError("記録のモデルが事前設定と違います")
    started = 0
    for key, folder, identity in jobs(out, plan):
        if limit is not None and started >= limit:
            break
        if (folder / (DAY + ".json")).exists():
            continue
        folder.mkdir(parents=True, exist_ok=True)
        try:
            with (folder / "started").open("x", encoding="ascii") as stream:
                stream.write(digest(identity))
        except FileExistsError:
            continue
        started += 1
        try:
            response = runner(model, plan["tasks"][key]["task"]["prompt"])
            if (not isinstance(response, dict) or set(response) != {"model", "text", "tokens", "ms"}
                    or not isinstance(response["text"], str) or not isinstance(response["model"], str)
                    or any(type(response[k]) is not int or response[k] < 0 for k in ("tokens", "ms"))):
                raise ValueError("モデル実行結果の形式が不正です")
            record = dict(identity, response=response)
        except Exception as exc:
            # 例外本文には実行元の個人情報が混ざり得るため、種類だけを残す。
            record = dict(identity, error=type(exc).__name__)
            save_once(folder, DAY, dict(record, checksum=digest(record)), indent=2)
            raise
        save_once(folder, DAY, dict(record, checksum=digest(record)), indent=2)
        if response["model"] != plan["model"]:
            raise ValueError("応答したモデルが事前設定と違います")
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
        marker = folder / "started"
        path = folder / (DAY + ".json")
        row = dict(job=identity["job"], status="pending", matched=False)
        rows.append(row)
        if not marker.exists() and not path.exists():
            continue
        if not marker.exists() or marker.read_text(encoding="ascii") != digest(identity):
            raise ValueError("試行開始の記録が一致しません")
        if not path.exists():
            row.update(status="interrupted")
            continue
        record = read(path)
        if record.pop("checksum") != digest(record) or any(record[k] != v for k, v in identity.items()):
            raise ValueError("試行の記録または回答が変わりました")
        if "error" in record:
            row.update(status="failed")
            continue
        response = record["response"]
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
