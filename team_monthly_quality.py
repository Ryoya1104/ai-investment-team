"""月初ごとの強気と弱気の応答を、将来の価格と切り離して再確認する。"""
from __future__ import annotations

import argparse
from collections import Counter

from earnings_study import read
from swing.forward import digest
from swing.record_store import save_once
import team_cross
import team_dialogue as dialogue
import team_exchange as ex
from team_inputs import private_folder
import team_monthly_trial as trials
import team_objections
import team_synthesis as synthesis


def stress(by_actor):
    output = {}
    for key in synthesis.QUESTIONS:
        a, b = (by_actor[name][key]["values"] for name in synthesis.MODELS)
        if len(a) != 4 or len(b) != 4:
            raise ValueError("両モデルと両順の対照が必要です")
        actors = {name: synthesis.changes(values) for name, values in zip(synthesis.MODELS, (a, b), strict=True)}
        before, after = set(a[:2]+b[:2]), set(a[2:]+b[2:])
        output[key] = dict(order_before=any(v["varied_before"] for v in actors.values()),
                           order_after=any(v["varied_after"] for v in actors.values()),
                           models_before=a[:2] != b[:2], models_after=a[2:] != b[2:],
                           unanimous_before=len(before) == 1, unanimous_after=len(after) == 1,
                           changed=any(v["different"] or v["reverse_different"] for v in actors.values()),
                           unanimous_change=len(before) == len(after) == 1 and before != after)
    return output


def issue(name, key, entry, row, case, rounds):
    own, first, repeat, last = (rounds[k][name] for k in ("own", "opponent", "control", "after"))
    answer = entry["response"]
    if answer.startswith(dialogue.REPLY):
        extra = answer.removeprefix(dialogue.REPLY)
        if (extra not in ex.ANSWERS.get(key, ()) or extra == row["強気"]
                or case["signs"].get(extra) != 1):
            raise ValueError("反論の根拠が元の資料と一致しません")
        category = "限定的"
    elif answer in (dialogue.ADMIT, dialogue.RESERVE, dialogue.SEPARATE):
        category = answer
    else:
        raise ValueError("再応答を分類できません")
    if key != "F5" and entry["observation"] != ex.observation(case, key):
        raise ValueError("論点の根拠が元の資料と異なります")
    initial = (row.get("再応答") or {}).get("応答対象") == key
    if initial and row["弱気"][ex.FOCUS] != key:
        raise ValueError("初回の再応答先と主な反証が異なります")
    return dict(**entry, initial=initial, category=category, first_disagreed=own != first,
                varied=first != repeat, changed=first != last, changed_only_after=first == repeat and first != last,
                effect_repeated=first["影響"] == repeat["影響"], effect_changed=first["影響"] != last["影響"])


def details(packet, record):
    if record["state"] in ("no_candidates", "held"):
        return {}
    if record["state"] != "complete":
        raise ValueError("未完了の試行があります")
    first, study, debate = (record[k] for k in ("initial", "test", "dialogue"))
    initial = first["rows"]
    cases = ex.public_cases(packet["rows"], include_flat=True, defer_rebound=True)
    if "notes" in packet:
        cases = ex.financial_cases(cases, packet["notes"])
    if set(cases) != set(initial):
        raise ValueError("日ごとの候補と初回回答が一致しません")
    groups = team_objections.extract(first, study, debate)
    original = team_cross.targets(cases, dict(comparison=first), packet.get("notes", {}))
    for label, data in original.items():
        if data["根拠資料"] != study.get("topics", {}).get(label, {}).get("根拠資料"):
            raise ValueError("当初の論点に用いた観測が一致しません")
    expected = {label: set(v["論点"]) for label, v in original.items()}
    if {k: set(v) for k, v in groups.items()} != expected:
        raise ValueError("取り上げるべき論点や会社が一致しません")
    rounds = debate["rounds"]
    targets = {label+"_"+key for label, keys in expected.items() for key in keys}
    if groups and (set(rounds) != {"own", "opponent", "control", "response", "after"}
                   or any(set(turn) != targets for turn in rounds.values())):
        raise ValueError("論点と議論の対象が異なります")
    result = {}
    for label, items in groups.items():
        row = initial[label]
        by_actor = {actor: study["rows"][actor][label] for actor in synthesis.MODELS}
        issues = {k: issue(label+"_"+k, k, v, row, cases[label], rounds) for k, v in items.items()}
        result[label] = dict(stress=stress(by_actor), issues=issues)
    return result


def summarize(days, records, rows):
    companies = [company for d in days for company in rows[d].values()]
    issues = [issue for company in companies for issue in company["issues"].values()]
    metrics = {key: sum(v[key] for v in issues) for key in
               ("initial", "first_disagreed", "varied", "changed", "changed_only_after", "effect_changed")}
    metrics["effect_changed_only_after"] = sum(v["effect_repeated"] and v["effect_changed"] for v in issues)
    choices = {}
    for question in synthesis.QUESTIONS:
        votes = [c["stress"][question] for c in companies]
        choices[question] = {k: sum(v[k] for v in votes) for k in votes[0]} if votes else {}
    total = sum(len(records[d]["initial"]["rows"]) for d in days if records[d]["state"] == "complete")
    counts = team_objections.summary([c["issues"] for c in companies])
    return dict(days=len(days), completed_cases=total, states=dict(Counter(records[d]["state"] for d in days)),
                without_topic=total-len(companies), **counts, **metrics,
                categories=dict(Counter(v["category"] for v in issues)), choices=choices)


def audit(source, records):
    days = sorted(source["packets"])
    if set(days) != set(records) or not set(source["overlap"]) <= set(days):
        raise ValueError("検査日が異なります")
    rows = {d: details(source["packets"][d], records[d]) for d in days}
    fresh = [d for d in days if d not in source["overlap"]]
    data = dict(version=1, date=source["date"], source=digest(source), trials=digest(records), daily=rows,
                full=summarize(days, records, rows), new_dates=summarize(fresh, records, rows))
    return dict(data, checksum=digest(data))


def evaluate(folder, inputs, *, save=False):
    records = trials.verified_results(folder, inputs)
    result = audit(inputs[0], records)
    path = folder / "quality" / (result["date"] + ".json")
    if save:
        save_once(path.parent, result["date"], result, indent=2)
    if not path.exists() or digest(read(path)) != digest(result):
        raise ValueError("対話の集計が未保存か再計算が一致しません")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trials.add_options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    folder = private_folder(args.folder)
    inputs = trials.load(folder, args.from_month, args.as_of, args.prior)
    data = evaluate(folder, inputs, save=args.save)
    for key in ("full", "new_dates"):
        s = data[key]
        print(key, s["states"], "成立", s["completed_cases"], "件　議論対象", s["companies"],
              "件　論点", s["issues"], "初回に応答", s["initial"], s["categories"])
        print("同じ質問で相違", s["varied"], "再応答を見て相違", s["changed"],
              "うち同じ質問は一致", s["changed_only_after"])
        for field, stats in s["choices"].items():
            print(field, stats)
    print("議論の一致・揺れを確認。追加の依頼なし。正解や収益は測っていません。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
