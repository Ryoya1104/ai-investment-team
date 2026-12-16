"""開示の版と利用可能時刻を点検し、ニュース担当の回答を検査する。"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from earnings_study import read, required
from swing.analyst import RULES, check_answer
from swing.backtest import BENCHMARK_CODE
from swing.daily import AiTask, DayPlan
from swing.forward import JST
from swing.materials import Material
from swing.paper import Candidate, DayRecord, Verdict
from swing.record_store import save_once

GUIDE = """日本株のニュース担当として、判断時刻までに確認した企業発表だけを読みます。
発表の新しさ、数週間の業績への影響、持続性と反対材料を考えてください。
一時的な利益や既知の計画の繰り返しだけでは推薦しません。影響が不明なら insufficient とします。
価格は与えていません。価格の推測は避け、exit_hint は event とし、price は null にしてください。
推薦・非推薦では同じ資料IDの fact と published を evidence に、同じ資料の risk を risks の引用に入れます。
entry_timing では発表の訂正等を待つ必要があるかを判断します。リストに値がないときは [] とします。"""


def instant(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("判断・公表・入手時刻には時差が必要です")
    return stamp.astimezone(JST)


def active(batch):
    """同一発表の最新版だけを選ぶ。公表されても入手前なら利用しない。"""
    code = batch["code"]
    if not re.fullmatch(r"[0-9][0-9A-Z]{3}0", code) or code == BENCHMARK_CODE:
        raise ValueError("国内株式の5桁コードが必要です")
    start, cutoff = instant(batch["since"]), instant(batch["as_of"])
    if start > cutoff or not isinstance(batch["events"], list):
        raise ValueError("対象期間と開示一覧を確認してください")
    groups = defaultdict(dict)
    for row in batch["events"]:
        if not isinstance(row, dict):
            raise ValueError("開示の形式が不正です")
        published, received = instant(row["published"]), instant(row["received"])
        if max(published, received) > cutoff or row["code"] != code:
            continue
        key = required(row, "event_id")
        version = row["revision"]
        if (type(version) is not int or version < 1 or received < published
                or row["status"] not in ("active", "withdrawn")):
            raise ValueError("版・入手時刻・状態の不正")
        source = urlsplit(required(row, "source"))
        if source.scheme != "https" or not source.hostname or source.username is not None:
            raise ValueError("開示のHTTPS URLが必要です")
        if row["status"] == "active":
            for field in ("headline", "fact", "risk"):
                required(row, field)
        entry = {k: row[k] for k in ("source", "status", "published")}
        if row["status"] == "active":
            entry.update({k: row[k] for k in ("headline", "fact", "risk")})
        prev = groups[key].get(version)
        if prev and prev[0] != entry:
            raise ValueError("同一発表・同一版の内容が矛盾しています")
        groups[key][version] = (entry, min(prev[1], received) if prev else received)
    visible = []
    for key, versions in sorted(groups.items()):
        last_time = None
        for n, version in enumerate(sorted(versions), 1):
            row, received = versions[version]
            published = instant(row["published"])
            if n != version or (last_time and published < last_time):
                raise ValueError("開示の版が欠落、または公表順が逆です")
            last_time = published
        if row["status"] == "active" and published >= start:
            visible.append(dict(row, event_id=key, revision=version, received=received.isoformat()))
    return visible


def task_for(batch, label):
    if not re.fullmatch("[A-Z][0-9]+", label):
        raise ValueError("銘柄の匿名ラベルが不正です")
    events = active(batch)
    if not events:
        return None
    materials = []
    for i, row in enumerate(events, 1):
        for field in ("published", "received", "revision", "headline", "fact", "risk"):
            materials.append(Material(f"N{i}", field, str(row[field])))
    return render_task(batch["code"], label, batch["as_of"], materials)


def render_task(code, label, at, materials):
    """照合済み開示を引用検査と同じ項目で整形する。"""
    if not re.fullmatch("[A-Z][0-9]+", label):
        raise ValueError("銘柄の匿名ラベルが不正です")
    rules = RULES.replace("{required}", "fact, published").replace("{{", "{").replace("}}", "}")
    # 開示中のタグや改行が指示文の区切りを作らないようJSON文字列で渡す。
    body = json.dumps([asdict(m) for m in materials], ensure_ascii=False)
    body = body.replace("<", "\\u003c").replace(">", "\\u003e")
    cutoff = instant(at).isoformat()
    prompt = (f"銘柄 {label}　判断時刻 {cutoff}\n{rules}\n\n"
              f"<materials>\n{body}\n</materials>\n\n<guidelines>\n{GUIDE}\n</guidelines>\n")
    return AiTask(code, "news", label, materials, prompt)


def validate(task, answer):
    if not isinstance(answer, dict):
        return ["回答はJSONオブジェクトにしてください"]
    if not isinstance(answer.get("risks"), list):
        return ["risks は一覧にしてください"]
    try:
        errors = check_answer(answer, task.materials, "news")
    except (TypeError, ValueError, AttributeError):
        return ["引用または回答の形式が不正です"]
    if errors:
        return errors
    missing = answer["missing"]
    if not isinstance(missing, list) or not all(isinstance(s, str) and s.strip() for s in missing):
        return ["missing の形式を確認してください"]
    if any(not r["text"].strip() for r in answer["risks"]):
        return ["懸念の説明が空です"]
    hint = answer["exit_hint"]
    if hint is not None:
        if (hint["type"] != "event" or "price" not in hint or hint["price"] is not None
                or not hint["condition"].strip()):
            return ["開示だけで価格を推定せず、確認する出来事を書いてください"]
        valid = [asdict(m) for m in task.materials]
        if not isinstance(hint.get("evidence"), list) or any(c not in valid for c in hint["evidence"]):
            return ["出口条件の引用が開示にありません"]
    if answer["verdict"] != "insufficient":
        fields = defaultdict(set)
        for cite in answer["evidence"]:
            fields[cite["material_id"]].add(cite["field"])
        risks = {c["material_id"] for r in answer["risks"] for c in r["evidence"] if c["field"] == "risk"}
        if not any({"published", "fact"} <= v and k in risks for k, v in fields.items()):
            return ["同じ発表の公表時刻、事実と反対材料を引用してください"]
    return []


def attach(plan, batch, answer):
    """既存の候補と統合し、検査した結果だけを統括用の記録へ渡す。"""
    code = batch["code"]
    if instant(batch["as_of"]).date().isoformat() != plan.date:
        raise ValueError("判断日と日次計画が違います")
    if (any(v.ai == "news" and v.code == code for v in plan.record.verdicts)
            or any(t.ai == "news" and t.code == code for t in plan.tasks)):
        raise ValueError("同じ銘柄のニュース判定は登録済みです")
    existing = next((c for c in plan.record.candidates if c.code == code), None)
    if existing and not existing.sent_to_ai:
        raise ValueError("提示対象から外れた候補です")
    label = next((k for k, c in plan.labels.items() if c == code), None)
    if label is None:
        label = next(f"S{i:02d}" for i in range(1, len(plan.labels) + 2) if f"S{i:02d}" not in plan.labels)
    task = task_for(batch, label)
    if task is None:
        raise ValueError("有効な発表がありません")
    errors = validate(task, answer)
    if not existing:
        plan.record.candidates.append(Candidate(code, ["news"]))
    elif "news" not in existing.viewpoints:
        existing.viewpoints.append("news")
    plan.labels[label] = code
    plan.tasks.append(task)
    verdict = "insufficient" if errors else answer["verdict"]
    plan.record.verdicts.append(Verdict(code, "news", verdict, counted=not errors))
    return errors


def demo():
    base = dict(code="11110", event_id="example", status="active", revision=1,
                published="2026-03-10T15:30:00+09:00", received="2026-03-10T15:32:00+09:00",
                source="https://example.org/1", headline="新規受注", fact="年間の受注額は80億円。",
                risk="原料費が上昇すれば利益率が低下する。")
    correction = dict(base, revision=2, published="2026-03-10T16:00:00+09:00",
                      received="2026-03-10T16:02:00+09:00", source="https://example.org/2",
                      headline="新規受注額の訂正", fact="年間の受注額を8億円に訂正。利益への影響は精査中。")
    return dict(code=base["code"], since="2026-03-10T00:00:00+09:00",
                as_of="2026-03-10T16:30:00+09:00", events=[base, correction])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true")
    source.add_argument("--input", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--answer", type=Path)
    args = parser.parse_args(argv)
    try:
        batch = demo() if args.demo else read(args.input)
        day = instant(batch["as_of"]).date().isoformat()
        task = task_for(batch, "S01")
        result = dict(date=day, code=batch["code"], as_of=batch["as_of"], events=active(batch),
                      prompt=task.prompt if task else None, model_calls=0)
        if args.out:
            folder = args.out / batch["code"]
            saved = save_once(folder / "prepared", day, result, indent=2)
        if args.answer:
            plan = DayPlan(day, DayRecord(day))
            answer = read(args.answer)
            errors = attach(plan, batch, answer)
            if errors:
                raise ValueError("、".join(errors))
            result.update(answer=answer, record=asdict(plan.record))
            if args.out:
                saved = save_once(folder / "checked", day, result, indent=2)
        if args.out:
            print(saved)
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except (KeyError, TypeError, ValueError, OSError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
