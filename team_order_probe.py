"""架空試験の強気・弱気に、同じ資料の引用先だけを逆順で提示する。"""
from __future__ import annotations

import json
import tempfile
from copy import deepcopy
from pathlib import Path

import team_debate
import team_report
import team_trial
from earnings_study import read
from swing.dividends import unique
from swing.forward import digest


def reverse_sources(job):
    """資料本文、前段の発言、判定・争点の選択肢は元のままにする。"""
    updated = deepcopy(job)
    prefix, mark, body = job["prompt"].partition("\n<資料>")
    instruction, sep, raw = prefix.rpartition("\n")
    if not mark or not sep or job["role"] not in ("bull", "bear"):
        raise ValueError("強気・弱気の依頼を確認してください")
    choices = json.loads(raw, object_pairs_hook=unique)
    fields = updated["schema"]["properties"]
    if choices != {key: spec["enum"] for key, spec in fields.items()} or len(choices["source"]) < 2:
        raise ValueError("選択肢の照合に失敗しました")
    choices["source"].reverse()
    fields["source"]["enum"].reverse()
    updated["prompt"] = instruction + sep + json.dumps(choices, ensure_ascii=False) + mark + body
    return updated


def compare(folder, report, call):
    if digest(call.plan) != digest(read(folder / "plan" / (report["date"] + ".json"))):
        raise ValueError("元のモデル・設定・入力と一致しません")
    expected = {r["name"]: r["prompt"] for r in report["calls"]}
    rows = []
    for label, company in report["candidates"].items():
        for role in ("bull", "bear"):
            original = company["debate"].get(role)
            if not original:
                continue
            key = label + "-" + role
            path = folder / "responses" / (key + "-1") / "request" / (report["date"] + ".json")
            job = read(path)["job"]
            if (job["label"] != label or job["role"] != role
                    or team_debate.identity(call.brief, job) != expected[key]):
                raise ValueError("元の発言と依頼が一致しません")
            probe = reverse_sources(job)
            answer = call(probe)
            row = dict(label=label, role=role, before={k: original[k] for k in ("source", "verdict", "issue")})
            rows.append(row)
            if answer is None:
                row.update(status="unanswered")
                continue
            try:
                parsed = team_debate.parse(probe, answer)
            except (ValueError, TypeError, AttributeError):
                row.update(status="invalid")
                continue
            row.update(status="compared", after=parsed, changed=[k for k in parsed if parsed[k] != original[k]])
    return rows


def main(argv=None):
    args = team_trial.arguments(__doc__, argv, probe=True)
    if args.out.resolve() == args.baseline.resolve():
        raise ValueError("元の試験とは別の保存先を指定してください")
    report = team_report.replay(args.baseline)
    with tempfile.TemporaryDirectory() as temp:
        call = team_trial.local_session(Path(temp), args.out, args.engine, args.weights, args.limit)
        call.pin(args.out / "baseline", dict(date=call.day, original=digest(report)))
        rows = compare(args.baseline, report, call)
    complete = [r for r in rows if r["status"] == "compared"]
    if rows and len(rows) == len(complete):
        call.pin(args.out / "comparison", dict(date=call.day, rows=rows, original=digest(report)))
    print("新規試行", sum(r["fresh"] for r in call.calls), "比較完了", len(complete), "/", len(rows))
    for key, name in (("source", "根拠"), ("verdict", "判定"), ("issue", "争点")):
        print(name, "変更", sum(key in r["changed"] for r in complete), "/", len(complete))


if __name__ == "__main__":
    main()
