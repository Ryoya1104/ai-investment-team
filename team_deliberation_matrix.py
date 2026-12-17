"""同じ追加の質問と応答を、注意書きの有無を変えて統括が評価した差を照合する。"""
from __future__ import annotations

import argparse
from collections import Counter

from swing.forward import digest
import team_deliberation as trial
import team_deliberation_cross as cross
import team_exchange as ex
from team_session import fixed

SUFFIXES = ("", "_again", "_reverse")
CELLS = ("plain_questions", "plain_dialogue", "questions", "dialogue")
EDGES = dict(plain=CELLS[:2], guided=CELLS[2:], question_note=CELLS[::2], reply_note=CELLS[1::2])


def steps(a, b):
    out = []
    for left, right in zip(a, b, strict=True):
        if left == right:
            out.append("same")
        elif right == ex.APPRAISE[0]:
            out.append("added")
        elif left == ex.APPRAISE[0]:
            out.append("removed")
        else:
            out.append("rating_only")
    return out


def contrast(values, a, b):
    ratings = [[r["評価"] for r in values[key]] for key in (a, b)]
    why = [[r["根拠"] for r in values[key]] for key in (a, b)]
    delta = steps(*ratings)
    track = [[r == ex.APPRAISE[0] for r in side] for side in ratings]
    steady = all(len(set(v)) == 1 for v in track)
    return dict(change=delta, stable_tracking=steady,
                stable_rating=all(len(set(v)) == 1 for v in ratings),
                basis=[x != y for x, y in zip(*why, strict=True)],
                stable_basis=all(len(set(v)) == 1 for v in why))


def joint(left, right):
    complete = left["stable_tracking"] and right["stable_tracking"]
    actions = [item["change"][0] for item in (left, right)]
    a, b = [s if s in ("added", "removed") else None for s in actions]
    if not complete:
        return "variable"
    if not a and not b:
        return "unchanged"
    if not a or not b:
        return "first_only" if a else "second_only"
    return a if a == b else "opposite"


def matrix(old, new):
    if old["state"] not in ("complete", "not_applicable"):
        raise ValueError("元の比較を確認できません")
    if not old.get("compared"):
        if new["state"] != "not_applicable":
            raise ValueError("対話なしの記録に追加の回答があります")
        return dict(status="no_dialogue" if old["state"] == "complete" else "not_applicable")
    if (new["state"] != "complete" or old["date"] != new["date"] or set(new["turns"]) != set(cross.ARMS)
            or set(old["turns"]) != {"original", *trial.ARMS}):
        raise ValueError("全条件の回答がそろっていません")
    labels = set(old["rows"])
    turns = dict(old["turns"], **{"plain_"+k: t for k, t in new["turns"].items()})
    if not labels or any(set(t["rows"]) != labels or t["priority"] is None or
                         any(r["評価"] not in ex.APPRAISE for r in t["rows"].values()) for t in turns.values()):
        raise ValueError("統括の判断と候補が一致しません")
    rows = {}
    for lab, info in old["rows"].items():
        prior = {k: turns[k]["rows"][lab] for k in ("original", "repeat", "timing")}
        cells = {k: [turns[k+suffix]["rows"][lab] for suffix in SUFFIXES] for k in CELLS}
        edges = {k: contrast(cells, a, b) for k, (a, b) in EDGES.items()}
        rows[lab] = dict(active=bool(info["issues"]), issues=info["issues"], prior=prior, cells=cells, edges=edges,
                         reply=joint(edges["plain"], edges["guided"]),
                         note=joint(edges["question_note"], edges["reply_note"]))
    return dict(status="compared", rows=rows, priorities={k: v["priority"] for k, v in turns.items()},
                chosen={k: sorted(lab for lab, row in v["rows"].items() if row["評価"] == ex.APPRAISE[0])
                        for k, v in turns.items()})

def summarize(rows):
    comparisons = {}
    for key in EDGES:
        series = [r["edges"][key] for r in rows]
        comparison = dict(changes=[dict(Counter(x["change"][i] for x in series)) for i in range(3)])
        for kind in ("tracking", "rating", "basis"):
            if kind == "tracking":
                changed = [x for x in series if x["change"][0] in ("added", "removed")]
            elif kind == "rating":
                changed = [x for x in series if x["change"][0] != "same"]
            else:
                changed = [x for x in series if x["basis"][0]]
            consistent = "stable_"+kind
            comparison[kind] = dict(primary=len(changed), stable=sum(x[consistent] for x in changed),
                                    variable=sum(not x[consistent] for x in series))
        comparisons[key] = comparison
    return dict(companies=len(rows), issues=sum(len(x["issues"]) for x in rows), pairs=comparisons,
                reply=dict(Counter(x["reply"] for x in rows)), note=dict(Counter(x["note"] for x in rows)))


def analyze(source, prior, fresh):
    days = sorted(source["packets"])
    if sorted(prior) != days or sorted(fresh) != days or not set(source["overlap"]) <= set(days):
        raise ValueError("統括の回答・比較日が一致しません")
    records = {d: matrix(prior[d], fresh[d]) for d in days}
    for d, batch in records.items():
        if (batch["status"] == "compared" and
                (prior[d]["date"] != d or set(batch["rows"]) != set(source["packets"][d]["rows"]))):
            raise ValueError("統括と会社の対応が違います")
    scopes = {}
    for scope in ("full", "new_dates"):
        dates = [d for d in days if scope == "full" or d not in source["overlap"]]
        all_rows = [v for d in dates for v in records[d].get("rows", {}).values()]
        scopes[scope] = dict(dates=dates, skipped={d: records[d]["status"] for d in dates if
                                                  records[d]["status"] != "compared"},
                             all=summarize(all_rows), active=summarize([v for v in all_rows if v["active"]]),
                             others=summarize([v for v in all_rows if not v["active"]]))
    data = dict(date=source["date"], version=1, source=digest(source), prior=digest(prior),
                fresh=digest(fresh), edges={k: list(v) for k, v in EDGES.items()}, observations=records,
                scopes=scopes, orders=False, changes_priority=False)
    return dict(data, checksum=digest(data))


def evaluate(root, packets, settings, source, *, save=False):
    samples, prior = cross.prepare(root, packets, settings)
    raw, n = cross.conduct(root, samples, settings)
    if n:
        raise ValueError("追加試行のない照合専用です")
    result = analyze(source, prior, raw)
    fixed(root / "matrix", source["date"], result, save)
    return result, prior, raw


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    trial.options(parser)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args(argv)
    cross.common.check(args, parser)
    report, *_ = evaluate(*trial.inputs(args), save=args.save)
    for scope, record in report["scopes"].items():
        print(scope, "追跡の変化", record["active"]["companies"], "件に追加対話。比較外", record["skipped"])
        for k, s in record["active"]["pairs"].items():
            print(k, "追跡の変更", s["tracking"]["primary"], "うち3組に共通", s["tracking"]["stable"])
        print("応答による追跡の変更と注意書きの有無", record["active"]["reply"])
    print("過去の検査・補足の再現。優先の変更・発注・追加のAI実行なし")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
