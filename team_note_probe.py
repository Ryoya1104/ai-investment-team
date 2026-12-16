"""決算の比較上の注意を伏せた場合と明示した場合で、追加確認の対象を検査する。"""
from __future__ import annotations

import json
import re

import team_exchange as ex
import team_extension
from team_notes import FLAGS
from team_signals import describe

# 元資料の表記の違いを保つ。空欄を「変更なし」と推定しない。
KINDS = {
    "MatChgSub": "重要な子会社の異動",
    "SigChgInC": "連結範囲の重要な変更",
    "ChgByASRev": "会計基準の改正による方針変更",
    "ChgNoASRev": "基準改正以外による会計方針変更",
    "ChgAcEst": "会計上の見積もりの変更",
    "RetroRst": "修正再表示",
}
DOCUMENTS = {
    "ChgAcEst": "見積もりの仮定と損益への影響額",
    "MatChgSub": "重要な子会社の異動に特化した記載と異動の時期",
    "ChgNoASRev": "基準の改正によらず会社が方針を変えた理由",
    "RetroRst": "過年度に誤りがあった場合の訂正前後の対照表",
    "SigChgInC": "連結に追加・除外された会社の範囲とその寄与",
    "ChgByASRev": "会計基準改正の適用に伴う移行調整",
}
TYPES = {f"資料{i}": key for i, key in enumerate(DOCUMENTS, 1)}
INCLUDE, SKIP = "確認", "特定できない"


def examples():
    notes = [("SigChgInC",), ("ChgAcEst",), ("MatChgSub",), ("RetroRst",),
             ("ChgNoASRev",), ("ChgByASRev",), ("SigChgInC", "ChgAcEst")]
    return {f"S{i:02}": dict(facts=["前年同期比で減収", "前年同期比で営業増益"], notes=list(keys))
            for i, keys in enumerate(notes, 1)}


def extract(cases, notes):
    data = {}
    for label, case in cases.items():
        flags = notes[label]
        if bool(flags) != ("F5" in case["signs"]):
            raise ValueError("注意の有無が一致しません")
        if flags:
            data[label] = dict(facts=[describe(k, case["signs"][k]) for k in ("F1", "F2")], notes=flags)
    return data


def request(data, detail, reverse):
    docs = {code: DOCUMENTS[TYPES[code]] for code in (reversed(TYPES) if reverse else TYPES)}
    shown = {}
    for label, row in data.items():
        if (not re.fullmatch("S[0-9]{2}", label) or not row["notes"] or not set(row["notes"]) <= FLAGS.keys()
                or len(set(row["notes"])) != len(row["notes"])):
            raise ValueError("確認対象の記号または注記が不正です")
        note = [KINDS[k] for k in row["notes"]] if detail else ["比較に注意を要する注記あり。種類不明"]
        shown[label] = {"業績": row["facts"], "注記": note}
    schema = ex.fields({label: ex.fields({code: dict(type="string", enum=[INCLUDE, SKIP]) for code in docs})
                        for label in data})
    prompt = ("判明した注記の種類に直接対応する追加資料だけを確認とする分類試験。"
              "会社ごとに、資料ごとに「確認」か「特定できない」を選ぶ。複数該当可。"
              "業績方向から注記の種類を推測しない。一般的な調査の有用性で選ばない。"
              "旧来の重要な子会社の異動と、より広い連結範囲の変更は別項目。"
              "外部知識、ツール、検索、ファイル操作、売買指示は禁止。JSONのみ。\n"
              + json.dumps(dict(対象=shown, 資料=docs), ensure_ascii=False, separators=(",", ":")))
    name = ("specified" if detail else "hidden") + ("_reverse" if reverse else "")
    return dict(name=name, prompt=prompt, schema=schema)


def study(data, call):
    if not data:
        return dict(state="not_applicable", results={})
    results = {}
    for detail, reverse in ((False, False), (True, True), (True, False), (False, True)):
        job = request(data, detail, reverse)
        answers = ex.parsed(job, call(job))
        scores = {}
        for label, row in data.items():
            expected = sorted(row["notes"]) if detail else []
            actual = (sorted(TYPES[k] for k, v in answers[label].items() if v == INCLUDE)
                      if label in answers else None)
            status = "missing" if actual is None else "matched" if actual == expected else "different"
            scores[label] = dict(expected=expected, chosen=actual, status=status)
        results[job["name"]] = scores
    incomplete = any(row["status"] == "missing" for scores in results.values() for row in scores.values())
    return dict(state="held" if incomplete else "complete", results=results)


def evaluate(out, plan, first, data, limit=0, runner=None):
    protocol = dict(version=1, data=data, options=DOCUMENTS, kinds=KINDS, hidden_expected=[],
                    grading="exact_set", attempts=1)
    return team_extension.conduct(out, plan, first, "notes", protocol, lambda call: study(data, call), limit, runner)


def main(argv=None):
    args = team_extension.arguments(__doc__, argv)
    plan, cases, first, notes = team_extension.baseline(args.out, args.input)
    data = examples() if args.demo else extract(cases, notes)
    runner = team_extension.executor(args, plan) if data else None
    result, fresh = evaluate(args.out, plan, first, data, args.limit, runner)
    print(result["state"], "新規", fresh, "対象", len(data))
    for name, scores in result.get("results", {}).items():
        print(name, "一致", sum(r["status"] == "matched" for r in scores.values()),
              "未回答・不備", sum(r["status"] == "missing" for r in scores.values()))
    return int(result["state"] == "held")


if __name__ == "__main__":
    raise SystemExit(main())
