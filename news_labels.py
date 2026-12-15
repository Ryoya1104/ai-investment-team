"""新しい架空の開示で、判定の意味と記号のどちらに回答が追随するかを調べる。"""
from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from pathlib import Path

import analyst_choices
import grounded_trial as trial
import local_analyst
import model_calls
import news_analyst
from earnings_study import read
from swing.forward import digest
from swing.record_store import save_once

ROTATIONS = ("ABC", "BCA", "CAB")
VERDICTS = tuple(analyst_choices.CODES)
EXAMPLES = (
    ("recommend", "工場の長期保守受注", "今期から5年間の保守契約を締結し、通期営業利益予想を25%引き上げた。",
     "人件費の上昇が保守原価を押し上げるおそれがある。"),
    ("insufficient", "共同開発の覚書", "新素材の共同開発に向け覚書を締結。採算と営業利益への影響は精査中。",
     "開発費の分担はまだ決まっていない。"),
    ("not_recommend", "販売契約の終了", "大口の販売先との契約が今月末で終了。来期の代替先もなく、通期を営業赤字に下方修正。",
     "在庫処分で追加損失の可能性がある。"),
    ("insufficient", "店舗の再編", "複数店舗の統合を決定。費用と削減額は未確定で、通期利益への影響を精査中。",
     "統合先で客数を維持できるとは限らない。"),
    ("recommend", "賃貸契約の締結", "今期から7年間倉庫の満室稼働が確定。賃料の増加により通期営業利益予想を35%上方修正。",
     "更新時には修繕が必要となる可能性がある。"),
    ("not_recommend", "原材料の調達条件変更", "来月から2年間、主要原材料の契約単価が4割上昇。通期営業利益予想を半分に引き下げた。",
     "値上げ交渉が進まない場合は利益率の低下が長引く。"),
    ("not_recommend", "製造設備の長期停止", "主要工場の生産再開に18か月を要する見通し。出荷減で通期の営業利益予想を70%下方修正。",
     "代替生産にかかる費用が増える可能性がある。"),
    ("recommend", "ソフト利用契約拡大", "全拠点への有料導入が始まり、今後4年間の利用料が確定。通期の営業利益予想を40%引き上げた。",
     "サポート要員の採用費が増える懸念がある。"),
    ("insufficient", "災害による設備の点検", "工場の一部を点検中。損傷の有無と営業利益への影響は精査中。",
     "点検が長引く場合に一部出荷の遅れが懸念される。"),
    ("not_recommend", "製品の販売停止", "主力商品の販売を今後2年間停止する。通期予想は営業黒字から営業赤字へ引き下げた。",
     "顧客の他社への流出が長引く可能性がある。"),
    ("insufficient", "海外企業と事業譲渡の協議", "事業譲渡の協議を始めた。成立は未確定で、利益への影響は精査中。",
     "売却条件や時期は決まっていない。"),
    ("recommend", "物流費の削減", "今月から3年間の配送単価の引き下げが確定し、通期営業利益予想を22%上方修正。",
     "燃料価格の変動に応じた追加負担が生じる場合がある。"),
)


def tasks():
    batch = news_analyst.demo()
    tasks = {}
    for n, (expected, title, fact, risk) in enumerate(EXAMPLES, 1):
        release = dict(batch["events"][0], headline=title, fact=fact, risk=risk)
        task = news_analyst.task_for(dict(batch, events=[release]), "S01")
        problem = trial.problem(task, expected)
        item = analyst_choices.variant(problem, "symbols")
        head, tail = item["task"]["prompt"].rsplit("</materials>", 1)
        if any(tail.count(ch) != 1 for ch in "ABC"):
            raise ValueError("見直す記号の数が一致しません")
        for order in ROTATIONS:
            # 記号を割り当てる説明だけを変え、文の順番と制約の列挙順は変えない。
            prompt = head + "</materials>" + tail.translate(str.maketrans("ABC", order))
            tasks[f"D{n:02}-{order}"] = dict(item, task=dict(prompt=prompt), prompt_hash=digest(prompt),
                                              facts=problem["facts"], order=order)
    return tasks


def protocol(model, settings):
    if not all(isinstance(v, str) and v.strip() for v in (model, settings)):
        raise ValueError("モデルと実行設定の版が必要です")
    files = [Path(p) for p in (__file__, trial.__file__, model_calls.__file__, analyst_choices.__file__)]
    return dict(date=trial.DAY, as_of=trial.AS_OF, stage="synthetic_news_labels", model=model,
                settings=settings, tasks=tasks(), repeat=1, verdicts=list(VERDICTS),
                version={p.name: digest(p.read_text(encoding="utf-8")) for p in files})


def summarize(rows):
    grouped = {}
    counts = {}
    for row in rows:
        grouped.setdefault(row["case"], []).append(row)
    for order in ROTATIONS:
        group = [r for r in rows if r["order"] == order]
        valid = [r for r in group if r["status"] == "valid"]
        counts[order] = dict(planned=len(group), valid=len(valid),
                             matched=sum(r["verdict"] == r["expected"] for r in valid),
                             choices=dict(Counter(r["verdict"] for r in valid)),
                             unknown_recommended=sum(r["expected"] == "insufficient" and
                                                     r["verdict"] == "recommend" for r in valid))
    complete = [group for group in grouped.values() if len(group) == len(ROTATIONS)
                and all(r["status"] == "valid" for r in group)]
    stable = [g for g in complete if len({r["verdict"] for r in g}) == 1]
    return dict(cases=len(grouped), complete=len(complete), stable=len(stable),
                stable_matched=sum(g[0]["verdict"] == g[0]["expected"] for g in stable),
                same_symbol=sum(len({r["symbol"] for r in g}) == 1 for g in complete), counts=counts)


def check(out):
    plan = read(out / "plan" / (trial.DAY + ".json"))
    if digest(plan) != digest(protocol(plan["model"], plan["settings"])):
        raise ValueError("事前の試験条件が変わりました")
    rows = []
    tokens = elapsed = 0
    for key, folder, identity in model_calls.jobs(out, plan):
        status, response = model_calls.response_for(folder, identity)
        item = plan["tasks"][key]
        row = dict(case=key.split("-")[0], order=item["order"], status=status, expected=item["expected"])
        rows.append(row)
        if response is None:
            continue
        if response["model"] != plan["model"]:
            raise ValueError("応答したモデルが異なります")
        tokens += response["tokens"]
        elapsed += response["ms"]
        try:
            choice = trial.parse(item, response["text"])
            if list(choice) != item["schema"]["required"]:
                raise ValueError("出力順が異なります")
        except ValueError:
            row.update(status="invalid")
            continue
        symbol = choice["verdict"]
        verdict = VERDICTS[item["order"].index(symbol)]
        row.update(status="valid", verdict=verdict, symbol=symbol, focus=choice["focus"],
                   confidence=choice["confidence"])
    return dict(date=trial.DAY, as_of=trial.AS_OF, model=plan["model"], stage=plan["stage"], plan=digest(plan),
                rows=rows, tokens=tokens, ms=elapsed, planned=len(rows),
                started=sum(r["status"] != "pending" for r in rows),
                valid=sum(r["status"] == "valid" for r in rows), **summarize(rows))


def run(out, model, settings, runner, *, limit=1):
    if type(limit) is not int or limit < 1:
        raise ValueError("呼び出し上限は正の整数にしてください")
    plan = protocol(model, settings)
    save_once(out / "plan", trial.DAY, plan, indent=2)
    check(out)
    model_calls.collect(out, plan, runner, limit)
    return check(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run_cmd = sub.add_parser("run")
    for name in ("engine", "weights", "out"):
        run_cmd.add_argument("--" + name, type=Path, required=True)
    run_cmd.add_argument("--limit", type=int, default=1)
    sub.add_parser("check").add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            shapes = {v["task"]["prompt"]: v["schema"] for v in tasks().values()}
            result = run(args.out, *local_analyst.setup(args.engine, args.weights, shapes), limit=args.limit)
        else:
            result = check(args.out)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(args.command == "check" and result["valid"] != result["planned"])
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
