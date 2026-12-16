"""強気の仮説に残った懸念を、出所別・論点別に確認する追加試験。"""
from __future__ import annotations

import team_exchange as ex
import team_extension
from team_note_probe import KINDS
from team_notes import QUESTIONS

GRADES = ["仮説を弱める", "裏付け不足", "別の懸念", "関係が薄い", "判断不能"]
CHECK = {
    "T1": "終値が25日線を回復し、維持できるか。",
    "T2": "25日線と75日線の上下関係が逆転するか。",
    "T3": "25日線の5日変化がプラスに戻るか。",
    "T4": "75日線の20日変化がプラスに戻るか。",
    "T5": "上昇日の平均出来高が下落日を上回るか。",
    "B1": "終値で直近の高値を更新するか。",
    "B2": "当日の出来高が20日平均を上回るか。",
    "B3": "終値が当日値幅の上半分に戻るか。",
    "F1": "同じ範囲での売上高の増減を確認できるか。",
    "F2": "同じ範囲での営業利益の増減を確認できるか。",
    "F3": "次の開示で営業CFがプラスに戻るか。",
    "F4": "次の会社予想で営業利益が引き上げられるか。",
    "F5": "決算の比較に影響し得る注記の内容を確認できるか。",
}
RECOGNIZE = "懸念を認める"
HOLD = "未解決"
BUFFER = "影響を限定的とみる・"


def targets(cases, first, notes):
    records = {}
    for label, case in cases.items():
        row = first["comparison"]["rows"][label]
        claim = row["強気"]
        if claim == ex.SKIP:
            continue
        issues = ex.objections(case)
        flags = notes.get(label, [])
        if notes and bool(flags) != ("F5" in case["signs"]):
            raise ValueError("決算注記の分類が異なります")
        evidence = ex.observations(case)
        if "F5" in case["signs"]:
            issues.append("F5")
            evidence["F5"] = ("比較上の注意　" + "・".join(KINDS[k] for k in flags) if flags
                              else "比較上の注意あり。種類は不明")
        if not issues:
            continue
        checks = {k: CHECK[k] for k in issues}
        if "T5" in checks and case.get("include_flat"):
            checks["T5"] = "上昇日の平均出来高が下落・変わらずの日の平均を上回るか。"
        if flags:
            checks["F5"] = " ".join(QUESTIONS[k] for k in flags)
        records[label] = dict(根拠資料=evidence, 専門=row["専門"], 強気=claim, 見直す条件=ex.CHECKS[claim],
                              論点=checks, 資料の不足=ex.pack(case)["不足"])
    return records


def grade(records, call, name, reverse=False):
    inputs, options = {}, {}
    for label, data in records.items():
        keys = list(data["論点"])[::(-1 if reverse else 1)]
        inputs[label] = {**data, "論点": keys}
        options[label] = {k: GRADES for k in keys}
    return ex.batch(call, name, "弱気側。各論点が強気の根拠の持続性にどう関係するかを個別に評価する。"
                    "直接の逆風と、支持する材料が乏しいだけの状態を区別。"
                    "出来高の不足や高値未達だけで反転と決めない。連結範囲の変更は比較上の問題で、"
                    "記載のない影響額や方向を推定しない。どれか一つを選ぶ必要はない。", inputs, options)


def responses(cases, records, judgments, call):
    inputs, options = {}, {}
    for label, data in records.items():
        if not all(label in ballot for ballot in judgments):
            continue
        inputs[label] = dict(**data, 弱気の各試行=[ballot[label] for ballot in judgments])
        options[label] = {}
        for key in data["論点"]:
            choices = [RECOGNIZE, HOLD]
            for other in ex.ANSWERS.get(key, ()):
                if cases[label]["signs"].get(other) == 1 and other != data["強気"]:
                    choices.append(BUFFER + other)
            options[label][key] = choices
    return ex.batch(call, "responses", "強気の再応答。全論点に個別に答える。試行の多数決はしない。"
                    "弱点は認めてよい。別の関連する根拠が実際に弱点の重みを減らす場合だけ"
                    "「影響を限定的とみる」を選ぶ。裏付けがなければ未解決。"
                    "注記の影響は集計値だけでは解決しない。", inputs, options)


def study(cases, records, first, call):
    if not records:
        return dict(state="not_applicable", rows={}, counts={})
    grades = [grade(records, call, "first"), grade(records, call, "reverse", True),
              grade(records, call, "again")]
    replies = responses(cases, records, grades, call)
    inputs, options = {}, {}
    rows, counts = {}, dict(issues=0, original=0, answered=0, varied=0, within=0, unconfirmed=0)
    for label, data in records.items():
        old = first["comparison"]["rows"][label]["再応答"]
        issues = {}
        for key, check in data["論点"].items():
            values = [answer.get(label, {}).get(key) for answer in grades]
            previous = bool(old and old["応答対象"] == key)
            answer = replies.get(label, {}).get(key)
            valid = None not in values
            changed = len(set(values)) > 1 if valid else None
            within = values[0] != values[2] if valid else None
            issues[key] = dict(grades=values, original=previous, reply=answer, check=check, varied=changed,
                               within=within)
            counts["issues"] += 1
            counts["original"] += previous
            counts["answered"] += answer is not None
            counts["unconfirmed"] += answer == HOLD
            counts["varied"] += bool(changed)
            counts["within"] += bool(within)
        rows[label] = dict(issues=issues)
        if label in replies:
            inputs[label] = dict(**data, 弱気の各試行=[answer[label] for answer in grades], 再応答=replies[label])
            options[label] = {"次の確認": [*issues, ex.SKIP]}
    follow = ex.batch(call, "follow", "統括の追加点検。仮説を検証する上で、次に確かめたい論点を一つ選ぶ。"
                      "解決済みと誤認せず、資料の不足や意見の割れを吟味する。選べなければ留保。"
                      "優先銘柄や売買の判断はしない。", inputs, options)
    for label, row in rows.items():
        row["next"] = follow.get(label, {}).get("次の確認")
    return dict(state="complete" if len(follow) == len(records) else "held", rows=rows, counts=counts)


def evaluate(out, plan, cases, first, notes, limit=0, runner=None):
    records = targets(cases, first, notes)
    spec = dict(version=1, targets=records, grades=GRADES, order=["normal", "reverse", "normal"],
                source="initial_claim", responds_to="all", changes_priority=False)
    return team_extension.conduct(out, plan, first, "cross", spec, lambda call: study(cases, records, first, call),
                                  limit, runner)


def main(argv=None):
    args = team_extension.arguments(__doc__, argv)
    plan, cases, first, notes = team_extension.baseline(args.out, args.input)
    runner = team_extension.executor(args, plan) if targets(cases, first, notes) else None
    result, fresh = evaluate(args.out, plan, cases, first, notes, args.limit, runner)
    print(result["state"], "新規", fresh, "論点別", result.get("counts", {}))
    return int(result["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
